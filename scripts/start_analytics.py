from pathlib import Path
import json, os, shutil, subprocess, sys, time
from urllib.request import ProxyHandler, build_opener

ROOT=Path(__file__).resolve().parents[1]
os.environ['PATH']=r'C:\Program Files\PostgreSQL\18\bin'+os.pathsep+os.environ.get('PATH','')
for line in (ROOT/'.env').read_text(encoding='utf-8-sig').splitlines():
    if line.strip() and not line.lstrip().startswith('#') and '=' in line:
        key,value=line.split('=',1);os.environ[key.strip()]=value


def _ollama_models(timeout=1.5):
    opener = build_opener(ProxyHandler({}))
    with opener.open('http://127.0.0.1:11434/api/tags', timeout=timeout) as resp:
        return json.loads(resp.read()).get('models') or []


def _ensure_ollama_running():
    """Ensure local Ollama inference daemon (127.0.0.1:11434) is running when installed."""
    try:
        return _ollama_models(timeout=1.0)
    except Exception:
        pass
    ollama_exe = shutil.which('ollama')
    if not ollama_exe:
        candidate = Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Ollama' / 'ollama.exe'
        if candidate.exists():
            ollama_exe = str(candidate)
    if not ollama_exe:
        return []
    try:
        flags = 0
        if os.name == 'nt':
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'DETACHED_PROCESS', 0)
        subprocess.Popen(
            [ollama_exe, 'serve'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
    except Exception:
        return []
    for _ in range(15):
        time.sleep(0.5)
        try:
            return _ollama_models(timeout=1.0)
        except Exception:
            continue
    return []


installed_models = _ensure_ollama_running()
installed_names = [m.get('name') for m in installed_models if m.get('name')]
if not os.environ.get('RETAIL_AI_MODEL') and installed_names:
    if 'eos-copilot:latest' in installed_names:
        os.environ['RETAIL_AI_MODEL'] = 'eos-copilot:latest'
    else:
        os.environ['RETAIL_AI_MODEL'] = installed_names[0]

sys.path.insert(0,str(ROOT/'src'))
from retail_app.server import main
main()
