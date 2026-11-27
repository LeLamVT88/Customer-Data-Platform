@echo off
rem Minimal Hadoop home for PySpark on Windows.
rem Spark only needs winutils.exe (and hadoop.dll on PATH) for native calls.
set HADOOP_HOME=%~dp0..
set HADOOP_PREFIX=%~dp0..
path %~dp0;%PATH%
