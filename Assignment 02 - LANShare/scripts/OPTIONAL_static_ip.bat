@echo off
REM ONLY needed if the automatic 169.254.x.x address does not appear (rare).
REM Run on PC A with "A", on PC B with "B" (as Administrator):  OPTIONAL_static_ip.bat A
REM Sets the wired adapter named "Ethernet" (change ADAPTER below if yours differs).
set ADAPTER=Ethernet
if /i "%1"=="A" (set IP=192.168.50.1) else if /i "%1"=="B" (set IP=192.168.50.2) else (
    echo Usage: OPTIONAL_static_ip.bat A   or   OPTIONAL_static_ip.bat B
    exit /b 1
)
netsh interface ipv4 set address name="%ADAPTER%" static %IP% 255.255.255.0
echo %ADAPTER% set to %IP%/24. To undo: netsh interface ipv4 set address name="%ADAPTER%" dhcp
pause
