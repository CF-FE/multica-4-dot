// Compiled only for the approved T001 planning window. No model or ledger operations.
using System;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Threading;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;

sealed partial class RoleService {
    const string Approval = "01a29c96-2588-7175-ab78-545976a11ce4";
    static readonly string Folder=AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Once=Path.Combine(Data, Approval);
    Timer deadlineTimer;
    [StructLayout(LayoutKind.Sequential)]
    struct Security { public int size; public IntPtr descriptor; public int inherit; }
    [StructLayout(LayoutKind.Sequential)]
    struct Limits {
        public long processTime,jobTime;
        public uint flags;
        public UIntPtr min,max;
        public uint active;
        public UIntPtr affinity;
        public uint priority,scheduling;
        public long a,b,c,d,e,f;
        public UIntPtr g,h,i,j;
    }
    [DllImport("kernel32",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern SafeFileHandle CreateJobObject(ref Security sa,string name);
    [DllImport("kernel32")] static extern bool SetInformationJobObject(SafeFileHandle h,int kind,ref Limits l,int size);
    [DllImport("kernel32")] static extern bool QueryInformationJobObject(SafeFileHandle h,int kind,[Out] byte[] buf,int n,IntPtr len);
    [DllImport("kernel32")] static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe,out uint pid);
    [DllImport("kernel32")] static extern bool GetNamedPipeClientSessionId(SafePipeHandle pipe,out uint session);
    [DllImport("kernel32")] static extern SafeFileHandle OpenProcess(uint access,bool inherit,uint pid);
    [DllImport("kernel32")] static extern bool GetExitCodeProcess(SafeFileHandle process,out uint code);
    [DllImport("kernel32")] static extern uint WaitForSingleObject(SafeFileHandle process,uint timeout);
    static void Save(string suffix,string line) {
        var acl=new FileSecurity();
        acl.SetAccessRuleProtection(true,false);
        acl.AddAccessRule(new FileSystemAccessRule(Sid,FileSystemRights.Modify,AccessControlType.Allow));
        acl.AddAccessRule(new FileSystemAccessRule(Admin,FileSystemRights.Read,AccessControlType.Allow));
        using(var f=new FileStream(Once+suffix,FileMode.CreateNew,FileSystemRights.Write,FileShare.None,4096,FileOptions.WriteThrough,acl)){
            var buf=Encoding.ASCII.GetBytes(line);
            f.Write(buf,0,buf.Length);f.Flush(true);
        }
    }
    void ArmPlan() {
        Require(IntPtr.Size==8 && File.ReadAllText(Path.Combine(Folder,Approval+".run")).Trim().Length==36);
        Save(".armed",File.ReadAllText(Path.Combine(Folder,Approval+".run")).Trim());
        deadlineTimer=new Timer(delegate { stop.Set(); Stop(); },null,300000,Timeout.Infinite);
    }
    static SafeFileHandle NewJob(string name) {
        var account=(SecurityIdentifier)new NTAccount(Environment.MachineName,"admin").Translate(typeof(SecurityIdentifier));
        var d=new RawSecurityDescriptor("D:P(A;;GA;;;"+Sid.Value+")(A;;0x0001;;;"+account.Value+")");
        byte[] raw=new byte[d.BinaryLength];d.GetBinaryForm(raw,0);
        var sa=new Security{size=Marshal.SizeOf(typeof(Security)),descriptor=Marshal.AllocHGlobal(raw.Length)};
        try {
            Marshal.Copy(raw,0,sa.descriptor,raw.Length);
            var job=CreateJobObject(ref sa,name);
            int err=Marshal.GetLastWin32Error();
            Require(!job.IsInvalid && err!=183);
            var limits=new Limits{flags=0x2008,active=1}; // Kill on close; no child process allowed.
            if(!SetInformationJobObject(job,9,ref limits,Marshal.SizeOf(typeof(Limits)))) {
                job.Dispose();throw new InvalidDataException();
            }
            return job;
        } finally { Marshal.FreeHGlobal(sa.descriptor); }
    }
    static byte[] Query(SafeFileHandle h,int kind) {
        byte[] b=new byte[80];
        Require(QueryInformationJobObject(h,kind,b,b.Length,IntPtr.Zero));
        return b;
    }
    string ReadPlanLine() {
        byte[] buf=new byte[1024];int n=0;
        while(n<buf.Length) {
            int count=server.Read(buf,n,buf.Length-n);
            Require(count>0);n+=count;
            if(buf[n-1]==10) return Encoding.ASCII.GetString(buf,0,n-1);
        }
        throw new InvalidDataException();
    }
    void Send(string s) { var b=Encoding.ASCII.GetBytes(s+"\n");server.Write(b,0,b.Length); }
    void ObservePlan(string[] a,string hash,DateTime until) {
        if(a[8]=="reader") {
            Send(File.ReadAllText(Once+".observed"));return;
        }
        Require(a[7]==File.ReadAllText(Once+".armed"));
        uint pid,session;
        Require(GetNamedPipeClientProcessId(server.SafePipeHandle,out pid) && pid>0);
        Require(GetNamedPipeClientSessionId(server.SafePipeHandle,out session));
        string coord=File.ReadAllText(Path.Combine(Folder,Approval+".window")).Trim();
        string[] fields=coord.Split(' ');
        Require(fields.Length==5 && fields[0]==a[7] && fields[1]==session.ToString()
            && Guid.Parse(fields[2]).ToString()==fields[2] && Regex.IsMatch(fields[3],@"\A[0-9a-f]{64}\z"));
        DateTime end=Epoch.AddSeconds(long.Parse(fields[4]));
        Require(end<=End && DateTime.UtcNow.AddSeconds(120)<end && end<=DateTime.UtcNow.AddMinutes(20));
        string key=coord+" "+pid+" "+hash;
        Save(".pending",key);
        string name=@"Global\Multica179-"+Guid.NewGuid().ToString("N");
        using(var job=NewJob(name)) {
            Send(name);
            Require(ReadPlanLine()==fields[3] && DateTime.UtcNow<until);
            using(var process=OpenProcess(0x101000,false,pid)) {
            Require(!process.IsInvalid && WaitForSingleObject(process,0)==258);
            var ids=Query(job,3);
            Require(BitConverter.ToUInt32(ids,0)==1 && BitConverter.ToUInt32(ids,4)==1
                && BitConverter.ToUInt64(ids,8)==pid && WaitForSingleObject(process,0)==258);
            Send("plan-only");
            string report=ReadPlanLine();
            Require(Regex.IsMatch(report,@"\A[0-9a-f]{64}\z"));
            DateTime limit=DateTime.UtcNow.AddSeconds(12);
            while(true) {
                var counts=Query(job,1);
                Require(BitConverter.ToUInt32(counts,36)==1 && DateTime.UtcNow<end && !stop.WaitOne(0));
                if(BitConverter.ToUInt32(counts,40)==0) break;
                Require(DateTime.UtcNow<limit); Thread.Sleep(50);
            }
            uint code;
            Require(WaitForSingleObject(process,2000)==0 && GetExitCodeProcess(process,out code)
                && code==0 && !stop.WaitOne(0) && DateTime.UtcNow<end);
            Save(".observed",key+" "+report+" exited active=0 total=1 exit=0");
            }
        }
    }
}
