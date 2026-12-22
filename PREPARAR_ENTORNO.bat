@echo off
rem Entorno de desarrollo: .venv con las dependencias y pytest
cd /d "%~dp0"
if not exist .venv python -m venv .venv
.venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt pytest
.venv\Scripts\python -m pytest
