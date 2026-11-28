@echo off
cd /d "%~dp0"
echo ============================================================
echo Before you start: charger = ON BATTERY (unplug the charger, battery above 60 percent)
echo Windows power mode (On battery row) must be: Best Performance
echo Close everything else. Do NOT touch the laptop until it says FINISHED. About 17 minutes.
echo ============================================================
pause
py runner.py --cond BAT_PERF_COLD --protocol phase1 --power bat --mode perf --thermal cold --cooldown 480 --pin 2 --runs 30
py runner.py --cond BAT_PERF_HOT --protocol phase1 --power bat --mode perf --thermal hot --heat-soak 180 --pin 2 --runs 30
echo FINISHED BAT_PERF. Now copy C:\lvk\data into Documents\lvk\data
pause
