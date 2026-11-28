@echo off
cd /d "%~dp0"
echo ============================================================
echo CONTROL EXPERIMENT: boost disabled. Charger plugged in, power mode = Best Performance.
echo This sets Maximum processor state to 99 percent, runs the test, then sets it back to 100.
echo About 11 minutes. Do NOT touch the laptop until it says FINISHED.
echo ============================================================
pause
powercfg /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMAX 99
powercfg /setactive SCHEME_CURRENT
echo Clock check: both numbers below should be clearly lower than 4 GHz and about equal. If they are still about 4 GHz, close this window and tell Claude.
bench.exe probe --ms 1000 --pin 2
bench.exe probe --ms 1000 --pin 2
pause
py runner.py --cond AC_PERF_COLD_NOTURBO --protocol phase1 --power ac --mode perf --thermal cold --turbo off --cooldown 480 --pin 2 --runs 30
powercfg /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMAX 100
powercfg /setactive SCHEME_CURRENT
echo FINISHED. Maximum processor state restored to 100 percent.
pause
