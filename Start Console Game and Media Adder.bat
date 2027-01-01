@echo off
rem Opens the Console Game and Media Adder window (no console window stays open).
where pythonw >nul 2>nul && (start "" pythonw "%~dp0Game Adder.pyw" & exit /b)
where pyw >nul 2>nul && (start "" pyw -3 "%~dp0Game Adder.pyw" & exit /b)
echo Python 3 was not found. Install it from python.org, then run:  pip install pillow
pause
