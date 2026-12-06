@echo off
rem Installs the RemoteRender agent on this render PC. Asks for administrator rights
rem (needed for the autostart task and the firewall rule) and keeps the window open.
rem
rem   Install-Agent.cmd                                 name = the computer name
rem   Install-Agent.cmd Render-01                       a name of your own
rem   Install-Agent.cmd Render-01 "D:\Shared\remote_render_nodes.txt"
rem                                                     and add this PC to the shared list

set "RR_NAME=%~1"
if "%RR_NAME%"=="" set "RR_NAME=%COMPUTERNAME%"
set "RR_LIST="
if not "%~2"=="" set "RR_LIST=,'-SharedList','\"%~2\"'"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-NoExit','-File','\"%~dp0Install-Agent.ps1\"','-Name','\"%RR_NAME%\"'%RR_LIST%"
