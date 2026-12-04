"""Read-only Windows process ownership check; no termination or broad exclusion."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import os
import re
import subprocess
import sys
import json

from .adapter import require

PATTERN = re.compile(r's1_profile|s1_recovery|s1_execute|s1_vertical|uvicorn|device_worker|pytest', re.I)


def windows_argv(command):
    require(isinstance(command,str) and bool(command), 'RECOVERY_UNKNOWN_ARGV')
    shell=ctypes.WinDLL('shell32',use_last_error=True)
    shell.CommandLineToArgvW.argtypes=[wintypes.LPCWSTR,ctypes.POINTER(ctypes.c_int)]
    shell.CommandLineToArgvW.restype=ctypes.POINTER(wintypes.LPWSTR)
    free=ctypes.WinDLL('kernel32',use_last_error=True).LocalFree
    free.argtypes=[ctypes.c_void_p];free.restype=ctypes.c_void_p
    count=ctypes.c_int();pointer=shell.CommandLineToArgvW(command,ctypes.byref(count))
    require(bool(pointer), 'RECOVERY_ARGV_PARSE')
    try:return [pointer[i] for i in range(count.value)]
    finally:free(ctypes.cast(pointer,ctypes.c_void_p))


def path(value,root):
    p=Path(value)
    return str((p if p.is_absolute() else Path(root)/p).resolve()).casefold()


def tail(argv,root):
    require(len(argv)==7 and argv[1:3]==['-B','-m'] and argv[5]=='--output', 'RECOVERY_EXACT_ARGV')
    return [*argv[1:6],path(argv[6],root)]


def classify(rows,current,parent,native,intended,root):
    """Pure classifier shared by native integration and adversarial controls."""
    require(isinstance(rows,list) and len({r['ProcessId'] for r in rows})==len(rows), 'RECOVERY_PROCESS_ROWS')
    byid={r['ProcessId']:r for r in rows}
    require(current in byid and parent in byid and current!=parent, 'RECOVERY_PROCESS_LINK')
    child,launcher=byid[current],byid[parent]
    venv=path(Path(root)/'.venv/Scripts/python.exe',root)
    require(child['ParentProcessId']==parent and path(launcher['ExecutablePath'],root)==venv
        and path(native[parent]['image'],root)==venv
        and path(child['ExecutablePath'],root)==path(native[current]['image'],root)
        and path(native[current]['image'],root)==path(sys._base_executable,root), 'RECOVERY_PROCESS_IMAGE')
    expected=tail(intended,root)
    # The Windows redirector rewrites sys.orig_argv[0] to the base interpreter;
    # sys.executable and the held parent image still identify the exact venv.
    require(path(sys.executable,root)==venv and path(intended[0],root) in
        {venv,path(native[current]['image'],root)}, 'RECOVERY_INTENDED_EXECUTABLE')
    for pid,row in ((current,child),(parent,launcher)):
        require(int(row['CreatedFileTime'])//10==native[pid]['created']//10
            and native[pid]['running'], 'RECOVERY_CREATION_IDENTITY')
        argv=windows_argv(row['CommandLine'])
        require(tail(argv,root)==expected and path(argv[0],root) in
            ({venv,path(native[current]['image'],root)} if pid==current else {venv}), 'RECOVERY_PROCESS_ARGV')
    require(native[parent]['created']<=native[current]['created'], 'RECOVERY_PROCESS_LIFETIME')
    require({r['ProcessId'] for r in rows if r['ParentProcessId']==parent}=={current},
        'RECOVERY_LAUNCHER_OTHER_CHILD')
    survivors=[]
    for row in rows:
        if row['ProcessId'] in (current,parent):continue
        if re.search('python',row['Name'],re.I):
            require(bool(row.get('CommandLine')) and bool(row.get('ExecutablePath')),
                'RECOVERY_UNKNOWN_PROCESS')
            if PATTERN.search(row['CommandLine']):
                survivors.append({k:row[k] for k in ('ProcessId','ParentProcessId','Name')})
    return dict(current_pid=current,excluded_launcher_pid=parent,
        current_created=native[current]['created'],launcher_created=native[parent]['created'],
        survivors=survivors,ownership_verified=True)


def inventory(root,intended):
    require(os.name=='nt','RECOVERY_WINDOWS_ONLY')
    current,parent=os.getpid(),os.getppid()
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    kernel.GetProcessTimes.argtypes=[wintypes.HANDLE,*[ctypes.POINTER(wintypes.FILETIME)]*4]
    kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
    kernel.WaitForSingleObject.restype=wintypes.DWORD
    handles={};native={}
    try:
        for pid in (current,parent):
            h=kernel.OpenProcess(0x1000|0x100000,False,pid)
            require(bool(h),'RECOVERY_PROCESS_HANDLE');handles[pid]=h
            times=[wintypes.FILETIME() for _ in range(4)]
            require(kernel.GetProcessTimes(h,*[ctypes.byref(t) for t in times]),'RECOVERY_PROCESS_TIME')
            size=wintypes.DWORD(32768);image=ctypes.create_unicode_buffer(size.value)
            require(kernel.QueryFullProcessImageNameW(h,0,image,ctypes.byref(size)),'RECOVERY_NATIVE_IMAGE')
            native[pid]=dict(created=(times[0].dwHighDateTime<<32)|times[0].dwLowDateTime,
                image=image.value,running=kernel.WaitForSingleObject(h,0)==258)
        command=("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[System.Text.UTF8Encoding]::new(); @(Get-CimInstance Win32_Process -ErrorAction Stop | "
            "Where-Object { $_.Name -match 'python' -or $_.ProcessId -in @("+str(current)+","+str(parent)+") -or $_.ParentProcessId -eq "+str(parent)+" } | "
            "Select-Object ProcessId,ParentProcessId,Name,ExecutablePath,CommandLine,@{Name='CreatedFileTime';Expression={$_.CreationDate.ToUniversalTime().ToFileTimeUtc().ToString()}}) | ConvertTo-Json -Compress")
        powershell=Path(os.environ['SYSTEMROOT'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        result=subprocess.run([str(powershell),'-NoProfile','-Command',command],capture_output=True,timeout=15)
        require(result.returncode==0 and bool(result.stdout.strip()),'RECOVERY_PROCESS_INVENTORY')
        rows=json.loads(result.stdout.decode('utf-8-sig'))
        rows=rows if isinstance(rows,list) else [rows]
        evidence=classify(rows,current,parent,native,intended,root)
        require(all(kernel.WaitForSingleObject(h,0)==258 for h in handles.values()),'RECOVERY_PROCESS_EXITED')
        return evidence
    finally:
        for h in handles.values():kernel.CloseHandle(h)
