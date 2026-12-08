"""Train and evaluate a deep Q-learning policy in an offline inventory sandbox."""
import argparse
from collections import defaultdict, deque
from datetime import timedelta
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
import random
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

import numpy as np
import torch
from twin.model import Config, SHELF_LIFE_DAYS, START, cost_on, demand, retail_price
from retail_app.inventory_rl import InventoryEnv, OBSERVATION_SIZE, TARGET_COVER_DAYS

ACTION_COUNT = len(TARGET_COVER_DAYS)

HISTORY_DAYS = 28
EPISODE_DAYS = 180
TRAIN_SEEDS = (7, 73, 2026)
TEST_CASES = (
    ('baseline', (42, 99, 303)),
    ('demand_surge', (42,)),
    ('supply_shock', (42,)),
)


class QNetwork(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.layers = torch.nn.Sequential(
            torch.nn.Linear(OBSERVATION_SIZE, 64),
            torch.nn.ReLU(),
            torch.nn.Linear(64, 64),
            torch.nn.ReLU(),
            torch.nn.Linear(64, ACTION_COUNT),
        )

    def forward(self, states):
        return self.layers(states)


class DQNAgent:
    def __init__(self, seed):
        torch.manual_seed(seed)
        torch.set_num_threads(2)
        self.policy = QNetwork()
        self.target = QNetwork()
        self.target.load_state_dict(self.policy.state_dict())
        self.optimizer = torch.optim.Adam(self.policy.parameters(), lr=0.0005)
        self.replay = deque(maxlen=20000)
        self.rng = random.Random(seed)
        self.steps = 0

    def select_action(self, observation, epsilon=0.0):
        if self.rng.random() < epsilon:
            return self.rng.randrange(ACTION_COUNT)
        with torch.no_grad():
            state = torch.from_numpy(observation).unsqueeze(0)
            return int(self.policy(state).argmax(dim=1).item())

    def remember(self, state, action, reward, next_state, done):
        self.replay.append((state, action, reward, next_state, done))

    def learn(self, batch_size=64):
        if len(self.replay) < batch_size:
            return
        batch = self.rng.sample(self.replay, batch_size)
        states, actions, rewards, next_states, dones = zip(*batch)
        states = torch.from_numpy(np.asarray(states, dtype=np.float32))
        actions = torch.tensor(actions, dtype=torch.int64).unsqueeze(1)
        rewards = torch.tensor(rewards, dtype=torch.float32)
        next_states = torch.from_numpy(np.asarray(next_states, dtype=np.float32))
        dones = torch.tensor(dones, dtype=torch.float32)

        current = self.policy(states).gather(1, actions).squeeze(1)
        with torch.no_grad():
            future = self.target(next_states).max(dim=1).values
            expected = rewards + 0.97 * future * (1 - dones)
        loss = torch.nn.functional.smooth_l1_loss(current, expected)
        self.optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(self.policy.parameters(), 1.0)
        self.optimizer.step()
        self.steps += 1
        if self.steps % 200 == 0:
            self.target.load_state_dict(self.policy.state_dict())


def build_series(seed, scenario):
    config = Config(
        seed=seed,
        scenario=scenario,
        products=12,
        customers=120,
        stores=2,
        suppliers=4,
        orders_per_day=16,
    )
    first_day = START
    start_date = START + timedelta(days=HISTORY_DAYS)
    series = {
        (store, product): [0] * (HISTORY_DAYS + EPISODE_DAYS)
        for store in range(1, config.stores + 1)
        for product in range(1, config.products + 1)
    }
    for offset in range(HISTORY_DAYS + EPISODE_DAYS):
        day = first_day + timedelta(days=offset)
        for order in demand(config, day):
            for line in order['lines']:
                series[(order['store'], line['product'])][offset] += line['qty']
    return {
        'seed': seed,
        'scenario': scenario,
        'start_date': start_date,
        'series': {
            key: (values[:HISTORY_DAYS], values[HISTORY_DAYS:])
            for key, values in series.items()
        },
    }


def make_env(dataset, store, product):
    history, future = dataset['series'][(store, product)]
    start = dataset['start_date']
    shelf_life = SHELF_LIFE_DAYS[(product - 1) // 6][(product - 1) % 6]
    return InventoryEnv(
        demands=future,
        history=history,
        start_date=start,
        unit_cost=cost_on(product, start),
        unit_price=retail_price(product, start),
        shelf_life_days=shelf_life,
        purchase_multiple=1 if product % 3 == 0 else 4,
        supplier=1 + (product - 1) % 4,
        seed=dataset['seed'] * 1000 + store * 100 + product,
        scenario=dataset['scenario'],
    )


def train_agent(datasets, episodes, seed):
    agent = DQNAgent(seed)
    rng = random.Random(seed)
    choices = [
        (dataset, store, product)
        for dataset in datasets
        for store in (1, 2)
        for product in range(1, 13)
    ]
    for episode in range(episodes):
        dataset, store, product = rng.choice(choices)
        env = make_env(dataset, store, product)
        observation = env.observation()
        epsilon = max(0.05, 1.0 - 0.95 * episode / max(episodes - 1, 1))
        done = False
        while not done:
            action = agent.select_action(observation, epsilon)
            next_observation, reward, done, _ = env.step(action)
            agent.remember(observation, action, reward, next_observation, done)
            agent.learn()
            observation = next_observation
    agent.policy.eval()
    return agent


def run_episode(dataset, store, product, agent=None):
    env = make_env(dataset, store, product)
    observation = env.observation()
    done = False
    while not done:
        action = env.heuristic_action() if agent is None else agent.select_action(observation)
        observation, _, done, _ = env.step(action)
    return env.metrics()


def summarize(results):
    totals = defaultdict(float)
    for result in results:
        for key in ('requested_units', 'sold_units', 'lost_units', 'expired_units',
                    'purchased_units', 'purchase_cost', 'holding_cost',
                    'shortage_penalty', 'profit'):
            totals[key] += result[key]
        totals['average_on_hand'] += result['average_on_hand']
        totals['ending_inventory_units'] += result['ending_inventory_units']
    count = len(results)
    totals['service_level'] = (
        totals['sold_units'] / totals['requested_units']
        if totals['requested_units'] else 1.0
    )
    totals['mean_average_on_hand'] = totals.pop('average_on_hand') / count
    totals['mean_ending_inventory_units'] = totals.pop('ending_inventory_units') / count
    totals['episodes'] = count
    return dict(totals)


def package_version(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def run(output, model_path, episodes, seed):
    torch.use_deterministic_algorithms(True)
    training = [build_series(item, 'baseline') for item in TRAIN_SEEDS]
    agent = train_agent(training, episodes, seed)

    report = {
        'protocol': {
            'scope': 'offline single-SKU simulation; no production integration or recommendations',
            'simulator': 'twin deterministic generated demand and SKU shelf-life assumptions',
            'training_seeds': list(TRAIN_SEEDS),
            'test_cases': [{'scenario': scenario, 'seeds': list(seeds)}
                           for scenario, seeds in TEST_CASES],
            'episode_days': EPISODE_DAYS,
            'history_days': HISTORY_DAYS,
            'reward': 'sales margin - lost-sale penalty - expiry write-off - holding cost + terminal salvage - pending-order cost',
            'actions': list(TARGET_COVER_DAYS),
            'heuristic': 'order to 21 days cover when inventory position falls below 7 days cover',
            'training_episodes': episodes,
            'seed': seed,
            'selection': 'fixed DQN configuration; no selection on test cases',
        },
        'results': {},
    }

    for scenario, seeds in TEST_CASES:
        dqn_results = []
        heuristic_results = []
        for test_seed in seeds:
            dataset = build_series(test_seed, scenario)
            for store in (1, 2):
                for product in range(1, 13):
                    dqn_results.append(run_episode(dataset, store, product, agent))
                    heuristic_results.append(run_episode(dataset, store, product))
        report['results'][scenario] = {
            'dqn': summarize(dqn_results),
            'heuristic': summarize(heuristic_results),
        }

    output.parent.mkdir(parents=True, exist_ok=True)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({
        'state_dict': agent.policy.state_dict(),
        'input_size': OBSERVATION_SIZE,
        'actions': list(TARGET_COVER_DAYS),
        'training_seeds': list(TRAIN_SEEDS),
    }, model_path)
    report['model'] = {
        'path': str(model_path.relative_to(ROOT)),
        'sha256': sha256(model_path.read_bytes()).hexdigest(),
    }
    report['packages'] = {
        'torch': package_version('torch'),
        'numpy': package_version('numpy'),
    }
    report['source_sha256'] = {
        name: sha256((ROOT / name).read_bytes()).hexdigest()
        for name in (
            'src/twin/model.py',
            'src/twin/behavior.py',
            'src/retail_app/inventory_rl.py',
            'src/twin/enterprise.py',
            'scripts/benchmark_inventory_rl.py',
        )
    }
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
        encoding='utf-8',
    )
    print(f'COMPLETE {output.relative_to(ROOT)}')
    for scenario, results in report['results'].items():
        dqn = results['dqn']
        heuristic = results['heuristic']
        print(
            f"{scenario}: DQN service={dqn['service_level']:.3f}, "
            f"lost={dqn['lost_units']:.0f}, expired={dqn['expired_units']:.0f}, "
            f"profit={dqn['profit']:.0f}; heuristic service={heuristic['service_level']:.3f}, "
            f"lost={heuristic['lost_units']:.0f}, expired={heuristic['expired_units']:.0f}, "
            f"profit={heuristic['profit']:.0f}",
            flush=True,
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--output',
        type=Path,
        default=ROOT / 'artifacts/operations/inventory-rl-offline-current.json',
    )
    parser.add_argument(
        '--model',
        type=Path,
        default=ROOT / 'artifacts/operations/inventory-rl-offline-current.pt',
    )
    parser.add_argument('--episodes', type=int, default=60)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.episodes < 1:
        parser.error('--episodes must be positive')
    run(args.output, args.model, args.episodes, args.seed)
