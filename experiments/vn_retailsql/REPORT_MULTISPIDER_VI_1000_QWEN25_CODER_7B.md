# MultiSpider-VI Stratified 1,000-Question Evaluation Report

## 1. Run & Environment Metadata
- **Benchmark**: `MultiSpider-VI` (`dev_vi_stratified_1000`, dialect `sqlite`)
- **Model**: `Qwen/Qwen2.5-Coder-7B-Instruct` (`4bit_nf4`)
- **Pipeline Config**: `B5_zs`
- **GPU**: `Tesla T4`
- **Examples / Domains**: `1000` examples across `20` unseen SQLite databases
- **Generated At**: `2026-12-17T07:24:08.195539+00:00`
- **Scored At**: `2026-12-17T07:36:26.147954+00:00`
- **Source Predictions**: `experiments\vn_retailsql\preds_multispider_vi_1000_Qwen_Qwen2.5-Coder-7B-Instruct_dev.json`

## 2. Overall Live SQLite Execution Metrics
| Metric | Value |
| :--- | ---: |
| Execution Accuracy (EX) | **65.3%** (653/1000) |
| EX Wilson 95% CI | [62.3%, 68.19%] |
| EX 20-DB Cluster Bootstrap 95% CI | [58.7%, 73.47%] (n_clusters=20) |
| Exact Match (EM) | 28.5% |
| Valid SQL Rate (AST) | 96.4% |
| SQL Table F1 / Column F1 | 94.70% / 90.13% |
| Total Repair Attempts | 100 |
| Latency P50 / P95 (ms) | 1492.54 / 3962.08 |
| Prompt / Completion Tokens | 847427 / 43867 |

## 3. Accuracy & Repair Breakdown by Difficulty
| Difficulty | Total | Passed | EX (%) | Wilson 95% CI | EM (%) | Valid SQL (%) | Repair Attempts | Repaired Passed |
| :--- | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: |
| easy | 240 | 216 | 90.0% | [85.55%, 93.19%] | 53.33% | 98.75% | 7 | 0 |
| medium | 431 | 268 | 62.18% | [57.51%, 66.63%] | 23.2% | 97.45% | 31 | 1 |
| hard | 168 | 105 | 62.5% | [54.98%, 69.46%] | 26.79% | 95.24% | 27 | 5 |
| extra | 161 | 64 | 39.75% | [32.52%, 47.46%] | 7.45% | 91.3% | 35 | 1 |

## 4. Accuracy & Repair Breakdown by Question Length Bucket
| Length Bucket | Total | Passed | EX (%) | Wilson 95% CI | EM (%) | Valid SQL (%) | Repair Attempts | Repaired Passed |
| :--- | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: |
| short | 332 | 271 | 81.63% | [77.11%, 85.42%] | 43.07% | 99.4% | 13 | 2 |
| medium | 347 | 213 | 61.38% | [56.16%, 66.35%] | 24.21% | 95.1% | 44 | 3 |
| long | 321 | 169 | 52.65% | [47.19%, 58.05%] | 18.07% | 94.7% | 43 | 2 |

## 5. Difficulty x Question Length Matrix (EX%)
| Difficulty \ Length | short (w<=14) | medium (15<=w<=20) | long (w>=21) |
| :--- | ---: | ---: | ---: |
| easy | 94.2% (130/138) | 83.54% (66/79) | 86.96% (20/23) |
| medium | 70.34% (83/118) | 61.38% (89/145) | 57.14% (96/168) |
| hard | 79.59% (39/49) | 60.66% (37/61) | 50.0% (29/58) |
| extra | 70.37% (19/27) | 33.87% (21/62) | 33.33% (24/72) |

## 6. Overall & Stratified Error Taxonomy
| Error Category | Count | Share of Failures (%) |
| :--- | ---: | ---: |
| `wrong_result` | 311 | 89.63% |
| `schema_qualification_error` | 18 | 5.19% |
| `disallowed_construct` | 10 | 2.88% |
| `syntax_error` | 8 | 2.31% |

### Error Modes by Difficulty & Length Bucket
- **Difficulty `easy`**: {"wrong_result": 21, "disallowed_construct": 2, "schema_qualification_error": 1}
- **Difficulty `medium`**: {"wrong_result": 152, "disallowed_construct": 7, "syntax_error": 3, "schema_qualification_error": 1}
- **Difficulty `hard`**: {"wrong_result": 55, "schema_qualification_error": 6, "syntax_error": 2}
- **Difficulty `extra`**: {"wrong_result": 83, "schema_qualification_error": 10, "syntax_error": 3, "disallowed_construct": 1}
- **Length `short`**: {"wrong_result": 59, "disallowed_construct": 1, "syntax_error": 1}
- **Length `medium`**: {"wrong_result": 117, "schema_qualification_error": 9, "disallowed_construct": 5, "syntax_error": 3}
- **Length `long`**: {"wrong_result": 135, "schema_qualification_error": 9, "disallowed_construct": 4, "syntax_error": 4}

## 7. Per-Domain Accuracy (20 Unseen SQLite Databases)
| Database | Total | Passed | Accuracy (%) |
| :--- | ---: | ---: | ---: |
| `battle_death` | 16 | 5 | 31.25% |
| `car_1` | 90 | 40 | 44.44% |
| `concert_singer` | 44 | 33 | 75.0% |
| `course_teach` | 27 | 26 | 96.3% |
| `cre_Doc_Template_Mgt` | 81 | 54 | 66.67% |
| `dog_kennels` | 78 | 42 | 53.85% |
| `employee_hire_evaluation` | 38 | 28 | 73.68% |
| `flight_2` | 79 | 65 | 82.28% |
| `museum_visit` | 17 | 13 | 76.47% |
| `network_1` | 55 | 44 | 80.0% |
| `orchestra` | 38 | 29 | 76.32% |
| `pets_1` | 41 | 21 | 51.22% |
| `poker_player` | 36 | 32 | 88.89% |
| `real_estate_properties` | 4 | 3 | 75.0% |
| `singer` | 28 | 25 | 89.29% |
| `student_transcripts_tracking` | 77 | 45 | 58.44% |
| `tvshow` | 61 | 49 | 80.33% |
| `voter_1` | 14 | 9 | 64.29% |
| `world_1` | 114 | 61 | 53.51% |
| `wta_1` | 62 | 29 | 46.77% |

## 8. Representative Observed Failure Examples
- **`MSVI_0012`** (`concert_singer`, `hard` / `long`, error=`wrong_result`): Liệt kê tên của tất cả các bài hát thuộc về những ca sĩ có tuổi lớn hơn độ tuổi trung bình .
  - Gold SQL: `SELECT song_name FROM singer WHERE age  >  (SELECT avg(age) FROM singer)`
  - Pred SQL: `SELECT Song_Name FROM singer JOIN singer_in_concert ON singer.Singer_ID = singer_in_concert.Singer_ID WHERE Age > (SELECT AVG(Age) FROM singer)`
- **`MSVI_0013`** (`concert_singer`, `hard` / `long`, error=`wrong_result`): Những ca sĩ lớn tuổi hơn độ tuổi trung bình đã phát hành các bài hát nào ? Cho biết tên của chúng .
  - Gold SQL: `SELECT song_name FROM singer WHERE age  >  (SELECT avg(age) FROM singer)`
  - Pred SQL: `SELECT s.Name FROM singer AS s JOIN singer_in_concert AS sic ON s.Singer_ID = sic.Singer_ID WHERE s.Age > (SELECT AVG(Age) FROM singer)`
- **`MSVI_0076`** (`pets_1`, `medium` / `long`, error=`schema_qualification_error`): Cho biết những cái tên khác nhau của tất cả các sinh viên có thú cưng và độ tuổi của họ .
  - Gold SQL: `SELECT DISTINCT T1.fname ,  T1.age FROM student AS T1 JOIN has_pet AS T2 ON T1.stuid  =  T2.stuid`
  - Pred SQL: `SELECT DISTINCT T2.Fname, T2.Lname, T1.pet_age FROM Pets AS T1 JOIN Has_Pet AS T2 ON T1.PetID = T2.PetID JOIN Student AS T3 ON T2.StuID = T3.StuID`
  - Error: `Cột hoặc bảng không khớp lược đồ: Unknown column: fname`
- **`MSVI_0102`** (`car_1`, `extra` / `long`, error=`schema_qualification_error`): Cho biết năm sản xuất của loại xe hơi được sản xuất sớm nhất cũng như là nhà sản xuất của loại xe này .
  - Gold SQL: `SELECT T2.Make ,  T1.Year FROM CARS_DATA AS T1 JOIN CAR_NAMES AS T2 ON T1.Id  =  T2.MakeId WHERE T1.Year  =  (SELECT min(YEAR) FROM CARS_DATA);`
  - Pred SQL: `SELECT T1.Year, T2.Maker FROM cars_data AS T1 JOIN car_names AS T2 ON T1.MakeId = T2.MakeId ORDER BY T1.Year ASC LIMIT 1`
  - Error: `Cột hoặc bảng không khớp lược đồ: Unknown column: maker`
- **`MSVI_0138`** (`car_1`, `medium` / `short`, error=`syntax_error`): TÌm edispl trung bình cho tất cả các xe của hãng volvos ?
  - Gold SQL: `SELECT avg(T2.edispl) FROM CAR_NAMES AS T1 JOIN CARS_DATA AS T2 ON T1.MakeId  =  T2.Id WHERE T1.Model  =  'volvo';`
  - Pred SQL: `SELECT AVG(cars_data.Edispl) FROM cars_data JOIN car_names ON cars_data.MakeId = car_names.MakeId JOIN car_makers ON car_names.MakeId = car_makers.Id WHERE car_makers.Make = 'volkswagen'"}}`
  - Error: `Lỗi từ vựng SQL: Error tokenizing '_makers.Id WHERE car_makers.Make = 'volkswagen'"}'`
- **`MSVI_0178`** (`car_1`, `extra` / `long`, error=`syntax_error`): Cho biết id và tên của tất cả các quốc gia có nhiều hơn 3 nhà sản xuất xe hơi hoặc sản xuất mẫu xe ' fiat ' .
  - Gold SQL: `select t1.countryid ,  t1.countryname from countries as t1 join car_makers as t2 on t1.countryid  =  t2.country group by t1.countryid having count(*)  >  3 union select t1.countryid ,  t1.countryname from countries as t1 join car_makers as t2 on t1.countryid  =  t2.country join model_list as t3 on t2.id  =  t3.maker where t3.model  =  'fiat';`
  - Pred SQL: `SELECT T1.CountryId, T1.CountryName FROM countries AS T1 JOIN car_makers AS T2 ON T1.CountryId = T2.Country GROUP BY T1.CountryId HAVING COUNT(T2.Id) > 3 OR T1.CountryId IN (SELECT T3.CountryId FROM car_makers AS T3 JOIN model_list AS T4 ON T3.Id = T4.Maker JOIN car_names AS T5 ON T4.ModelId = T5.ModelId WHERE T5.Make = 'fiat' GROUP BY T3.CountryId)"}}`
  - Error: `Lỗi từ vựng SQL: Error tokenizing 'd WHERE T5.Make = 'fiat' GROUP BY T3.CountryId)"}'`
- **`MSVI_0456`** (`wta_1`, `medium` / `medium`, error=`disallowed_construct`): Sắp xếp tên đầy đủ của tất cả người chơi theo thứ tự ngày sinh .
  - Gold SQL: `SELECT first_name ,  last_name FROM players ORDER BY birth_date`
  - Pred SQL: `SELECT CONCAT(first_name, ' ', last_name) AS full_name FROM players ORDER BY birth_date`
  - Error: `Cấu trúc AST không được phép: concat`
- **`MSVI_0458`** (`wta_1`, `medium` / `long`, error=`disallowed_construct`): Sắp xếp tên đầy đủ của tất cả những người chơi thuận ' tay trái ' theo thứ tự ngày sinh .
  - Gold SQL: `SELECT first_name ,  last_name FROM players WHERE hand  =  'L' ORDER BY birth_date`
  - Pred SQL: `SELECT players.first_name || ' ' || players.last_name AS full_name FROM players INNER JOIN matches ON players.player_id = matches.loser_id WHERE players.hand = 'L' ORDER BY players.birth_date`
  - Error: `Cấu trúc AST không được phép: dpipe`
