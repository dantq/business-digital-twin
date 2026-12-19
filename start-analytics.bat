@echo off
cd /d "%~dp0"
where py >nul 2>&1 && (
  py -3.14 -c "import lightgbm, psycopg, sqlglot" >nul 2>&1 && (
    py -3.14 "%~dp0scripts\start_analytics.py"
    goto :done
  )
)
if exist "C:\Users\ADMIN\AppData\Local\Python\pythoncore-3.14-64\python.exe" (
  "C:\Users\ADMIN\AppData\Local\Python\pythoncore-3.14-64\python.exe" -c "import lightgbm, psycopg, sqlglot" >nul 2>&1 && (
    "C:\Users\ADMIN\AppData\Local\Python\pythoncore-3.14-64\python.exe" "%~dp0scripts\start_analytics.py"
    goto :done
  )
)
"%~dp0.venv\Scripts\python.exe" "%~dp0scripts\start_analytics.py"
:done
pause
