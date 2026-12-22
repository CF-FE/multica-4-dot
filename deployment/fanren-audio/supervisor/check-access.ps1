# Read only. Run with the maintenance account after the service has stopped.
# Returns maximum effective masks, not bearer material. Check both controls.
$ErrorActionPreference='Stop'
Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.ComponentModel;
public static class Boundary {
 [StructLayout(LayoutKind.Sequential)] struct Request {public uint mask; public IntPtr sid, types; public uint count; public IntPtr optional;}
 [StructLayout(LayoutKind.Sequential)] struct Reply {public uint count; public IntPtr mask, sacl, status;}
 [DllImport("advapi32.dll",SetLastError=true)] static extern bool OpenProcessToken(IntPtr h, uint access, out IntPtr token);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
 [DllImport("authz.dll",SetLastError=true)] static extern bool AuthzInitializeResourceManager(uint flags, IntPtr a,IntPtr b,IntPtr c,string name,out IntPtr rm);
 [DllImport("authz.dll",SetLastError=true)] static extern bool AuthzInitializeContextFromToken(uint flags,IntPtr token,IntPtr rm,IntPtr time,long id,IntPtr args,out IntPtr ctx);
 [DllImport("authz.dll",SetLastError=true)] static extern bool AuthzAccessCheck(uint flags,IntPtr ctx,ref Request req,IntPtr audit,byte[] sd,IntPtr extra,uint count,ref Reply rep,IntPtr results);
 [DllImport("authz.dll")] static extern bool AuthzFreeContext(IntPtr ctx);
 [DllImport("authz.dll")] static extern bool AuthzFreeResourceManager(IntPtr rm);
 [DllImport("advapi32.dll",SetLastError=true)] static extern bool QueryServiceObjectSecurity(IntPtr h,uint info,byte[] data,uint length,out uint needed);
 public static byte[] ServiceSD(IntPtr h) {
  uint n; QueryServiceObjectSecurity(h,7,null,0,out n);
  byte[] sd=new byte[n]; Ok(QueryServiceObjectSecurity(h,7,sd,n,out n));return sd;
 }
 static void Ok(bool b) { if(!b)throw new Win32Exception(Marshal.GetLastWin32Error()); }
 public static uint Rights(int pid,byte[] sd) {
  IntPtr z=IntPtr.Zero,t=z,rm=z,ctx=z,v=Marshal.AllocHGlobal(8);
  try {
   using(var p=Process.GetProcessById(pid)) { Ok(OpenProcessToken(p.Handle,8,out t)); }
   Ok(AuthzInitializeResourceManager(1,z,z,z,null,out rm));
   Ok(AuthzInitializeContextFromToken(0,t,rm,z,0,z,out ctx));
   Request req=new Request{mask=0x02000000};
   Reply rep=new Reply{count=1,mask=v,status=IntPtr.Add(v,4)};
   Ok(AuthzAccessCheck(0,ctx,ref req,z,sd,z,0,ref rep,z));
   int status=Marshal.ReadInt32(v,4);
   if(status!=0 && status!=5) throw new Win32Exception(status);
   return (uint)Marshal.ReadInt32(v);
  } finally {
    if(ctx!=z)AuthzFreeContext(ctx);
    if(rm!=z)AuthzFreeResourceManager(rm);
    if(t!=z)CloseHandle(t);
    Marshal.FreeHGlobal(v);
  }
 }
}
'@
$daemons=@(Get-CimInstance Win32_Process -Filter "Name='multica.exe'" | Where-Object {$_.CommandLine -match 'daemon'})
if(!$daemons.Count){throw 'no active daemon'}
$name='Multica179Supervisor'
$service=Get-Service -Name $name
try { $bytes=[Boundary]::ServiceSD($service.ServiceHandle.DangerousGetHandle()) }
finally { $service.Dispose() }
foreach ($daemon in $daemons) {
 $m=@()
 foreach($p in @("$env:ProgramData\$name","$env:ProgramData\$name\supervision.sqlite3","$env:ProgramFiles\$name","$env:ProgramFiles\$name\VerifyService.exe")){
  $m+=[Boundary]::Rights($daemon.ProcessId,(Get-Acl -LiteralPath $p).GetSecurityDescriptorBinaryForm())
 }
 $svc=[Boundary]::Rights($daemon.ProcessId,$bytes)
 [ordered]@{files=$m;service=$svc;file_mutation=[bool]@($m|Where-Object {($_ -band 0xD0156) -ne 0}).Count;service_mutation=[bool]($svc -band 0xD01F2)} |ConvertTo-Json -Compress
}
$admin=[Boundary]::Rights($PID,$bytes)
$regular=[Boundary]::Rights($daemons[0].ProcessId,(Get-Acl -LiteralPath "$env:windir\System32\notepad.exe").GetSecurityDescriptorBinaryForm())
if (!$admin -or !$regular) {throw 'unconfirmed positive controls'}
[ordered]@{admin_service=$admin;daemon_system_read=$regular}|ConvertTo-Json -Compress
