@echo off
rem Prints the effective clock of every logical CPU. P-cores show the highest clocks; E-cores clearly less.
rem Close other programs first. Takes about 6 seconds.
for /L %%i in (0,1,11) do bench.exe probe --ms 400 --pin %%i
