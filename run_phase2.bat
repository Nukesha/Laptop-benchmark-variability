@echo off
cd /d C:\lvk
echo ==========================================================
echo  PHASE 2: 3 NAIVE + 3 PROTOCOL sessions, alternating (about 45 min)
echo  Charger must be CONNECTED the whole time. Close everything else.
echo  Do not touch the laptop while a session is running.
echo ==========================================================
pause

echo.
echo ### 1/6 NAIVE: set Settings - System - Power and battery - Power mode (Plugged in) = BALANCED
pause
py runner.py --cond NAIVE_S1 --protocol naive --power ac --mode bal --runs 30

echo.
echo ### 2/6 PROTOCOL: set Power mode (Plugged in) = BEST PERFORMANCE. Then wait.
pause
timeout /t 120 /nobreak
py runner.py --cond PROTO_S1 --protocol proto --power ac --mode perf --heat-soak 180 --warmup 3 --pin 2 --high --runs 30

echo.
echo ### 3/6 NAIVE: set Power mode (Plugged in) = BALANCED
pause
timeout /t 120 /nobreak
py runner.py --cond NAIVE_S2 --protocol naive --power ac --mode bal --runs 30

echo.
echo ### 4/6 PROTOCOL: set Power mode (Plugged in) = BEST PERFORMANCE
pause
timeout /t 120 /nobreak
py runner.py --cond PROTO_S2 --protocol proto --power ac --mode perf --heat-soak 180 --warmup 3 --pin 2 --high --runs 30

echo.
echo ### 5/6 NAIVE: set Power mode (Plugged in) = BALANCED
pause
timeout /t 120 /nobreak
py runner.py --cond NAIVE_S3 --protocol naive --power ac --mode bal --runs 30

echo.
echo ### 6/6 PROTOCOL: set Power mode (Plugged in) = BEST PERFORMANCE
pause
timeout /t 120 /nobreak
py runner.py --cond PROTO_S3 --protocol proto --power ac --mode perf --heat-soak 180 --warmup 3 --pin 2 --high --runs 30

echo.
echo ALL 6 SESSIONS DONE. Write to Claude: "phase 2 done".
pause
