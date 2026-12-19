@echo off
setlocal EnableExtensions
REM ===========================================================================
REM  build.cmd  -  standalone build script (no vcvars, no reg.exe)
REM
REM  usage:
REM      build.cmd            build both targets
REM      build.cmd mock       build desktop overlay  PhysxPUBGMock.exe
REM      build.cmd aurora     build launcher anim    AuroraLauncher.exe
REM
REM  layout:
REM      core\          source (mock + ue4math + util)
REM      build\         obj / pdb
REM      *.exe          output, sitting next to this script
REM ===========================================================================

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

REM ---- MSVC / SDK 路径自动探测（环境变量可覆盖）----
REM 先认 VS2022 BuildTools / Community / Enterprise 下最新 MSVC，
REM 再扫 Windows Kits\10\Include 里版本最高的 SDK。
if not defined MSVC call :find_msvc
goto :after_probe

:find_msvc
if exist "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC" for /f "delims=" %%V in ('dir /b /ad /o-n "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC"') do if not defined MSVC set "MSVC=C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC\%%V"
if not defined MSVC if exist "C:\Program Files (x86)\Microsoft Visual Studio\2022\Community\VC\Tools\MSVC" for /f "delims=" %%V in ('dir /b /ad /o-n "C:\Program Files (x86)\Microsoft Visual Studio\2022\Community\VC\Tools\MSVC"') do if not defined MSVC set "MSVC=C:\Program Files (x86)\Microsoft Visual Studio\2022\Community\VC\Tools\MSVC\%%V"
if not defined MSVC if exist "C:\Program Files (x86)\Microsoft Visual Studio\2022\Enterprise\VC\Tools\MSVC" for /f "delims=" %%V in ('dir /b /ad /o-n "C:\Program Files (x86)\Microsoft Visual Studio\2022\Enterprise\VC\Tools\MSVC"') do if not defined MSVC set "MSVC=C:\Program Files (x86)\Microsoft Visual Studio\2022\Enterprise\VC\Tools\MSVC\%%V"
if not defined MSVC if exist "D:\Visual Studio\2026\Community\VC\Tools\MSVC" for /f "delims=" %%V in ('dir /b /ad /o-n "D:\Visual Studio\2026\Community\VC\Tools\MSVC"') do if not defined MSVC set "MSVC=D:\Visual Studio\2026\Community\VC\Tools\MSVC\%%V"
exit /b 0

:after_probe
if not defined MSVC (
  echo [FAIL] 找不到 MSVC 工具集，可 set MSVC=... 后重试
  exit /b 1
)

if not defined SDKI (
  for /f "delims=" %%V in ('dir /b /ad /o-n "C:\Program Files (x86)\Windows Kits\10\Include" 2^>nul') do if not defined SDKI set "SDKI=C:\Program Files (x86)\Windows Kits\10\Include\%%V"
)
if not defined SDKL (
  if defined SDKI set "SDKL=%SDKI:Include=Lib%"
)

set "CLCHECK=%MSVC%\bin\Hostx64\x64\cl.exe"
if exist "%CLCHECK%" goto :cl_ok
echo [FAIL] cl.exe 不存在: %MSVC%
exit /b 1
:cl_ok
if exist "%SDKI%\um" goto :sdk_ok
echo [FAIL] Windows SDK 头不存在: %SDKI%
exit /b 1
:sdk_ok

echo [build] MSVC=%MSVC%
echo [build] SDK =%SDKI%

set "PATH=%MSVC%\bin\Hostx64\x64;%PATH%"
set "INCLUDE=%MSVC%\include;%SDKI%\ucrt;%SDKI%\um;%SDKI%\shared;%SDKI%\winrt;%SDKI%\cppwinrt"
set "LIB=%MSVC%\lib\x64;%SDKL%\ucrt\x64;%SDKL%\um\x64"

if not exist "%ROOT%\build" mkdir "%ROOT%\build"

set CFLAGS=/nologo /std:c++20 /EHsc /O2 /utf-8 /MD /W3 /wd4996 /wd4828
set INCS=/I "%ROOT%\core" /I "%ROOT%\core\mock" /I "%ROOT%" /I "%ROOT%\third_party\tinyobjloader"
set MATHSRC="%ROOT%\core\ue4math\vector.cpp" "%ROOT%\core\ue4math\matrix.cpp" "%ROOT%\core\ue4math\quat.cpp" "%ROOT%\core\ue4math\rotator.cpp" "%ROOT%\core\ue4math\transform.cpp" "%ROOT%\core\util\VectorHelper.cpp" "%ROOT%\core\mock\tinyobj_impl.cpp"
set LIBS=/link user32.lib gdi32.lib dwmapi.lib winmm.lib /SUBSYSTEM:WINDOWS /ENTRY:mainCRTStartup

set TARGET=%~1
if "%TARGET%"=="" set TARGET=all

if /i "%TARGET%"=="aurora" goto build_aurora

:build_mock
echo [build] PhysxPUBGMock.exe ...
cl %CFLAGS% /FI"%ROOT%\core\mock\WinPre.h" %INCS% /Fo:"%ROOT%\build\\" /Fd:"%ROOT%\build\mock.pdb" /Fe:"%ROOT%\PhysxPUBGMock.exe" "%ROOT%\core\mock\main_mock.cpp" %MATHSRC% %LIBS%
if errorlevel 1 (
  echo [FAIL] PhysxPUBGMock
  exit /b 1
)
echo [ ok ] PhysxPUBGMock.exe
if /i "%TARGET%"=="mock" goto done

:build_aurora
if not exist "%ROOT%\core\mock\main_launcher.cpp" (
  echo [skip] core\mock\main_launcher.cpp not found
  goto done
)
echo [build] AuroraLauncher.exe ...
cl %CFLAGS% /FI"%ROOT%\core\mock\WinPre.h" %INCS% /Fo:"%ROOT%\build\\" /Fd:"%ROOT%\build\aurora.pdb" /Fe:"%ROOT%\AuroraLauncher.exe" "%ROOT%\core\mock\main_launcher.cpp" %MATHSRC% %LIBS%
if errorlevel 1 (
  echo [FAIL] AuroraLauncher
  exit /b 1
)
echo [ ok ] AuroraLauncher.exe

:done
echo.
echo BUILD_DONE
endlocal
