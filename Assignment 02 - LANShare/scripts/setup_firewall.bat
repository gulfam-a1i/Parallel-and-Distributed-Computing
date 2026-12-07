@echo off
REM Run once on EACH PC (asks for Administrator). Lets LANShare through Windows Firewall:
REM   TCP 50500  file transfer (incoming)
REM   UDP 50501  auto-discovery (incoming)
REM   ICMP echo  so "ping" works for testing
REM Windows usually also shows an "Allow access" pop-up the first time LANShare runs:
REM tick BOTH Private and Public there, because a bare cable is often an "Unidentified (Public)" network.
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting Administrator permission...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
netsh advfirewall firewall delete rule name="LANShare TCP" >nul 2>&1
netsh advfirewall firewall delete rule name="LANShare UDP" >nul 2>&1
netsh advfirewall firewall delete rule name="LANShare Ping" >nul 2>&1
netsh advfirewall firewall add rule name="LANShare TCP" dir=in action=allow protocol=TCP localport=50500 profile=any
netsh advfirewall firewall add rule name="LANShare UDP" dir=in action=allow protocol=UDP localport=50501 profile=any
netsh advfirewall firewall add rule name="LANShare Ping" dir=in action=allow protocol=icmpv4:8,any profile=any
echo.
echo Firewall rules added. You can now open LANShare.
pause
