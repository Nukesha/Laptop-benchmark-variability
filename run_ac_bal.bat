@echo off
cd /d "%~dp0"
echo ============================================================
echo Before you start: charger = PLUGGED IN
echo Windows power mode (Plugged in row) must be: Balanced
echo Close everything else. Do NOT touch the laptop until it says FINISHED. About 17 minutes.
echo ============================================================
pause
py runner.py --cond AC_BAL_COLD --protocol phase1 --power ac --mode bal --thermal cold --cooldown 480 --pin 2 --runs 30
py runner.py --cond AC_BAL_HOT --protocol phase1 --power ac --mode bal --thermal hot --heat-soak 180 --pin 2 --runs 30
echo FINISHED AC_BAL. Now copy C:\lvk\data into Documents\lvk\data
pause
