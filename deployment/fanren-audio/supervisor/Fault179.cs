// Single CLOU-179 fault projection. No input arguments or database access.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32.SafeHandles;

sealed class Fault179 : ServiceBase {
    const string Sid="S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911";
    const string TaskId="01a29e05-b952-7f23-8622-d37d82b1f477";
    const string Data=@"C:\ProgramData\Multica179Supervisor";
    static readonly string Home=AppDomain.CurrentDomain.BaseDirectory;
    static readonly JavaScriptSerializer Json=new JavaScriptSerializer{MaxJsonLength=1024,RecursionLimit=6};
    NamedPipeServerStream channel;
    Timer timer;
    [DllImport("kernel32")] static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe,out uint pid);
    static void Need(bool ok){if(!ok)throw new InvalidDataException();}
    [StructLayout(LayoutKind.Sequential)]
    struct SecurityAttributes { public int size; public IntPtr descriptor; public int inherit; }
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true,ExactSpelling=true)]
    static extern SafePipeHandle CreateNamedPipeW(string name,uint access,uint mode,uint instances,
                         uint output,uint input,uint timeout,ref SecurityAttributes security);
    static NamedPipeServerStream LocalOperator(PipeSecurity acl){
        // SSH runs a local administrator with a network logon SID. Block
        // remote pipe opens in the kernel; no fallback to a remote-capable pipe.
        const uint DUPLEX=3, OVERLAPPED=0x40000000, FIRST_INSTANCE=0x80000, REJECT_REMOTE=8;
        var bytes=GCHandle.Alloc(acl.GetSecurityDescriptorBinaryForm(),GCHandleType.Pinned);
        try{
            var sa=new SecurityAttributes{size=Marshal.SizeOf(typeof(SecurityAttributes)),
                                          descriptor=bytes.AddrOfPinnedObject(),inherit=0};
            var handle=CreateNamedPipeW(@"\\.\pipe\Multica179.Fault.01a29e05-b952",DUPLEX|OVERLAPPED|FIRST_INSTANCE,
                                         REJECT_REMOTE,1,65536,65536,0,ref sa);
            int error=Marshal.GetLastWin32Error();
            if(handle.IsInvalid){handle.Dispose();throw new System.ComponentModel.Win32Exception(error);}
            try{return new NamedPipeServerStream(PipeDirection.InOut,true,false,handle);}
            catch{handle.Dispose();throw;}
        }finally{bytes.Free();}
    }

    [StructLayout(LayoutKind.Sequential)]
    struct Info {
        public uint attributes,cl,ch,al,ah,wl,wh,volume,sizeHigh,sizeLow,links,high,low;
    }
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle h,out Info info);

    static void Match(Info x,string sddl){
        const long expected=639335449765569957L-504911232000000000L;
        Need(x.volume==0x10e6cc3f && x.high==0x00020000 && x.low==0x0010c7ea && x.links==1 &&
             x.attributes==32 && x.sizeHigh==0 && x.sizeLow==403 &&
             ((long)x.ch<<32|x.cl)==expected && ((long)x.wh<<32|x.wl)==expected);
        Need(sddl=="O:"+Sid+"G:"+Sid+"D:(A;ID;FA;;;SY)(A;ID;0x1301bf;;;"+Sid+")");
    }
    static void Verify(FileStream f){
        Info x;
        Need(GetFileInformationByHandle(f.SafeFileHandle,out x));
        Match(x,f.GetAccessControl().GetSecurityDescriptorSddlForm(
            AccessControlSections.Owner|AccessControlSections.Group|AccessControlSections.Access));
    }
    static byte[] Project(){
        string file=Path.Combine(Data,TaskId+".fault.json");
        foreach(string p in new[]{@"C:\ProgramData",Data,file})
            Need((File.GetAttributes(p)&FileAttributes.ReparsePoint)==0);
        using(var s=File.Open(file,FileMode.Open,FileAccess.Read,FileShare.Read)){
            Verify(s);
            using(var br=new BinaryReader(s)){
                var buf=br.ReadBytes(403);
                Need(buf.Length==403 && s.Position==s.Length);
                Verify(s);
                return Filter(buf);
            }
        }
    }

    // Only table constants may supply text in the result. A null records an
    // unmapped frame without ever copying a filename or function from input.
    static readonly string[] Errors={"ValueError","TypeError","KeyError","IndexError","RuntimeError","AttributeError",
        "FileNotFoundError","FileExistsError","PermissionError","OSError","TimeoutError","BrokenPipeError","EOFError",
        "ConnectionError","ConnectionResetError","NotADirectoryError","IsADirectoryError","InvalidOperation",
        "TimeoutExpired","CalledProcessError","OperationalError","IntegrityError","DatabaseError","ProgrammingError",
        "OverflowError","UnicodeDecodeError","UnicodeEncodeError","JSONDecodeError","NameError","UnboundLocalError",
        "AssertionError","StopIteration","MemoryError","ImportError","ModuleNotFoundError","ArgumentError","Error","error"};
    static object Frame(string file,int line,string name){
        if(file=="take_server.py" && name=="send" && line>=36 && line<=39)return new object[]{"take_server.py",line,"send"};
        if(file=="take_server.py" && name=="receive" && line>=42 && line<=46)return new object[]{"take_server.py",line,"receive"};
        if(file=="take_server.py" && name=="fixed" && line>=49 && line<=52)return new object[]{"take_server.py",line,"fixed"};
        if(file=="take_server.py" && name=="operator" && line>=55 && line<=57)return new object[]{"take_server.py",line,"operator"};
        if(file=="take_server.py" && name=="check_deadline" && line>=60 && line<=61)return new object[]{"take_server.py",line,"check_deadline"};
        if(file=="take_server.py" && name=="main" && line>=332 && line<=341)return new object[]{"take_server.py",line,"main"};
        if(file=="take_server.py" && name=="__init__" && line>=65 && line<=85)return new object[]{"take_server.py",line,"__init__"};
        if(file=="take_server.py" && name=="principal" && line>=87 && line<=89)return new object[]{"take_server.py",line,"principal"};
        if(file=="take_server.py" && name=="authorize" && line>=91 && line<=98)return new object[]{"take_server.py",line,"authorize"};
        if(file=="take_server.py" && name=="observation" && line>=100 && line<=106)return new object[]{"take_server.py",line,"observation"};
        if(file=="take_server.py" && name=="service_ledger_lock" && line>=109 && line<=156)return new object[]{"take_server.py",line,"service_ledger_lock"};
        if(file=="take_server.py" && name=="attach" && line>=158 && line<=182)return new object[]{"take_server.py",line,"attach"};
        if(file=="take_server.py" && name=="root" && line>=184 && line<=185)return new object[]{"take_server.py",line,"root"};
        if(file=="take_server.py" && name=="lookup" && line>=187 && line<=194)return new object[]{"take_server.py",line,"lookup"};
        if(file=="take_server.py" && name=="check_parent" && line>=196 && line<=203)return new object[]{"take_server.py",line,"check_parent"};
        if(file=="take_server.py" && name=="worker" && line>=205 && line<=228)return new object[]{"take_server.py",line,"worker"};
        if(file=="take_server.py" && name=="permit" && line>=230 && line<=267)return new object[]{"take_server.py",line,"permit"};
        if(file=="take_server.py" && name=="evidence" && line>=269 && line<=278)return new object[]{"take_server.py",line,"evidence"};
        if(file=="take_server.py" && name=="record" && line>=280 && line<=329)return new object[]{"take_server.py",line,"record"};
        if(file=="take_server.py" && name=="<module>" && line>=346 && line<=346)return new object[]{"take_server.py",line,"<module>"};
        if(file=="first_episode.py" && name=="require" && line>=22 && line<=24)return new object[]{"first_episode.py",line,"require"};
        if(file=="first_episode.py" && name=="unique" && line>=27 && line<=30)return new object[]{"first_episode.py",line,"unique"};
        if(file=="first_episode.py" && name=="load" && line>=33 && line<=34)return new object[]{"first_episode.py",line,"load"};
        if(file=="first_episode.py" && name=="digest" && line>=37 && line<=38)return new object[]{"first_episode.py",line,"digest"};
        if(file=="first_episode.py" && name=="canonical" && line>=41 && line<=42)return new object[]{"first_episode.py",line,"canonical"};
        if(file=="first_episode.py" && name=="uuid" && line>=45 && line<=47)return new object[]{"first_episode.py",line,"uuid"};
        if(file=="first_episode.py" && name=="asset" && line>=50 && line<=59)return new object[]{"first_episode.py",line,"asset"};
        if(file=="first_episode.py" && name=="compile_turns" && line>=62 && line<=121)return new object[]{"first_episode.py",line,"compile_turns"};
        if(file=="first_episode.py" && name=="compile_profile" && line>=124 && line<=128)return new object[]{"first_episode.py",line,"compile_profile"};
        if(file=="first_episode.py" && name=="check_supply" && line>=131 && line<=138)return new object[]{"first_episode.py",line,"check_supply"};
        if(file=="first_episode.py" && name=="role_group" && line>=141 && line<=158)return new object[]{"first_episode.py",line,"role_group"};
        if(file=="first_episode.py" && name=="narrator_profile" && line>=165 && line<=174)return new object[]{"first_episode.py",line,"narrator_profile"};
        if(file=="first_episode.py" && name=="_compile_inputs" && line>=177 && line<=292)return new object[]{"first_episode.py",line,"_compile_inputs"};
        if(file=="first_episode.py" && name=="inspect" && line>=295 && line<=305)return new object[]{"first_episode.py",line,"inspect"};
        if(file=="first_supervision.py" && name=="_key" && line>=24 && line<=30)return new object[]{"first_supervision.py",line,"_key"};
        if(file=="first_supervision.py" && name=="_choose" && line>=33 && line<=41)return new object[]{"first_supervision.py",line,"_choose"};
        if(file=="first_supervision.py" && name=="reserve_start" && line>=44 && line<=46)return new object[]{"first_supervision.py",line,"reserve_start"};
        if(file=="first_supervision.py" && name=="start_identity" && line>=49 && line<=54)return new object[]{"first_supervision.py",line,"start_identity"};
        if(file=="first_supervision.py" && name=="source" && line>=57 && line<=64)return new object[]{"first_supervision.py",line,"source"};
        if(file=="first_supervision.py" && name=="attended" && line>=67 && line<=69)return new object[]{"first_supervision.py",line,"attended"};
        if(file=="first_supervision.py" && name=="claim_start" && line>=72 && line<=87)return new object[]{"first_supervision.py",line,"claim_start"};
        if(file=="first_supervision.py" && name=="check_start" && line>=90 && line<=94)return new object[]{"first_supervision.py",line,"check_start"};
        if(file=="first_supervision.py" && name=="seal" && line>=97 && line<=98)return new object[]{"first_supervision.py",line,"seal"};
        if(file=="first_supervision.py" && name=="_record" && line>=101 && line<=105)return new object[]{"first_supervision.py",line,"_record"};
        if(file=="first_supervision.py" && name=="readback" && line>=108 && line<=116)return new object[]{"first_supervision.py",line,"readback"};
        if(file=="first_supervision.py" && name=="_completed" && line>=119 && line<=157)return new object[]{"first_supervision.py",line,"_completed"};
        if(file=="first_supervision.py" && name=="finish" && line>=160 && line<=185)return new object[]{"first_supervision.py",line,"finish"};
        if(file=="first_provider.py" && name=="scheduler_terminal" && line>=170 && line<=211)return new object[]{"first_provider.py",line,"scheduler_terminal"};
        if(file=="first_provider.py" && name=="__init__" && line>=13 && line<=23)return new object[]{"first_provider.py",line,"__init__"};
        if(file=="first_provider.py" && name=="_check" && line>=25 && line<=48)return new object[]{"first_provider.py",line,"_check"};
        if(file=="first_provider.py" && name=="_held" && line>=50 && line<=55)return new object[]{"first_provider.py",line,"_held"};
        if(file=="first_provider.py" && name=="request" && line>=57 && line<=125)return new object[]{"first_provider.py",line,"request"};
        if(file=="first_provider.py" && name=="collect" && line>=127 && line<=132)return new object[]{"first_provider.py",line,"collect"};
        if(file=="first_provider.py" && name=="__init__" && line>=137 && line<=138)return new object[]{"first_provider.py",line,"__init__"};
        if(file=="first_provider.py" && name=="reserve_start" && line>=140 && line<=141)return new object[]{"first_provider.py",line,"reserve_start"};
        if(file=="first_provider.py" && name=="readback" && line>=143 && line<=144)return new object[]{"first_provider.py",line,"readback"};
        if(file=="first_provider.py" && name=="before_claim" && line>=146 && line<=148)return new object[]{"first_provider.py",line,"before_claim"};
        if(file=="first_provider.py" && name=="launch" && line>=150 && line<=151)return new object[]{"first_provider.py",line,"launch"};
        if(file=="first_provider.py" && name=="terminal" && line>=153 && line<=154)return new object[]{"first_provider.py",line,"terminal"};
        if(file=="first_provider.py" && name=="ledger_preview" && line>=156 && line<=157)return new object[]{"first_provider.py",line,"ledger_preview"};
        if(file=="first_provider.py" && name=="ledger_history" && line>=159 && line<=160)return new object[]{"first_provider.py",line,"ledger_history"};
        if(file=="first_provider.py" && name=="ledger_readback" && line>=162 && line<=163)return new object[]{"first_provider.py",line,"ledger_readback"};
        if(file=="first_provider.py" && name=="ledger_transition" && line>=165 && line<=167)return new object[]{"first_provider.py",line,"ledger_transition"};
        if(file=="first_workspace.py" && name=="_secure" && line>=27 && line<=55)return new object[]{"first_workspace.py",line,"_secure"};
        if(file=="first_workspace.py" && name=="_stat" && line>=58 && line<=67)return new object[]{"first_workspace.py",line,"_stat"};
        if(file=="first_workspace.py" && name=="supervisor_snapshot" && line>=70 && line<=80)return new object[]{"first_workspace.py",line,"supervisor_snapshot"};
        if(file=="first_workspace.py" && name=="_continuity" && line>=83 && line<=146)return new object[]{"first_workspace.py",line,"_continuity"};
        if(file=="first_workspace.py" && name=="_ledger" && line>=149 && line<=185)return new object[]{"first_workspace.py",line,"_ledger"};
        if(file=="first_workspace.py" && name=="root" && line>=188 && line<=220)return new object[]{"first_workspace.py",line,"root"};
        if(file=="first_workspace.py" && name=="verify_claim" && line>=95 && line<=118)return new object[]{"first_workspace.py",line,"verify_claim"};
        if(file=="first_quota.py" && name=="validate_limits" && line>=19 && line<=23)return new object[]{"first_quota.py",line,"validate_limits"};
        if(file=="first_quota.py" && name=="_check_path" && line>=26 && line<=34)return new object[]{"first_quota.py",line,"_check_path"};
        if(file=="first_quota.py" && name=="_sidecars" && line>=37 && line<=45)return new object[]{"first_quota.py",line,"_sidecars"};
        if(file=="first_quota.py" && name=="_validate_segment" && line>=48 && line<=80)return new object[]{"first_quota.py",line,"_validate_segment"};
        if(file=="first_quota.py" && name=="_check_split" && line>=83 && line<=108)return new object[]{"first_quota.py",line,"_check_split"};
        if(file=="first_quota.py" && name=="_charge" && line>=111 && line<=167)return new object[]{"first_quota.py",line,"_charge"};
        if(file=="first_quota.py" && name=="_schema" && line>=170 && line<=174)return new object[]{"first_quota.py",line,"_schema"};
        if(file=="first_quota.py" && name=="_history" && line>=177 && line<=189)return new object[]{"first_quota.py",line,"_history"};
        if(file=="first_quota.py" && name=="_post" && line>=192 && line<=211)return new object[]{"first_quota.py",line,"_post"};
        if(file=="first_quota.py" && name=="preview" && line>=214 && line<=215)return new object[]{"first_quota.py",line,"preview"};
        if(file=="first_quota.py" && name=="reserve" && line>=218 && line<=219)return new object[]{"first_quota.py",line,"reserve"};
        if(file=="first_quota.py" && name=="confirm" && line>=222 && line<=242)return new object[]{"first_quota.py",line,"confirm"};
        if(file=="trusted_take.py" && name=="api" && line>=18 && line<=22)return new object[]{"trusted_take.py",line,"api"};
        if(file=="trusted_take.py" && name=="kernel" && line>=25 && line<=26)return new object[]{"trusted_take.py",line,"kernel"};
        if(file=="trusted_take.py" && name=="checked" && line>=29 && line<=32)return new object[]{"trusted_take.py",line,"checked"};
        if(file=="trusted_take.py" && name=="server_identity" && line>=35 && line<=52)return new object[]{"trusted_take.py",line,"server_identity"};
        if(file=="trusted_take.py" && name=="parent_of" && line>=69 && line<=82)return new object[]{"trusted_take.py",line,"parent_of"};
        if(file=="trusted_take.py" && name=="inspect_process" && line>=85 && line<=101)return new object[]{"trusted_take.py",line,"inspect_process"};
        if(file=="trusted_take.py" && name=="__init__" && line>=105 && line<=116)return new object[]{"trusted_take.py",line,"__init__"};
        if(file=="trusted_take.py" && name=="open" && line>=118 && line<=122)return new object[]{"trusted_take.py",line,"open"};
        if(file=="trusted_take.py" && name=="inspect" && line>=124 && line<=125)return new object[]{"trusted_take.py",line,"inspect"};
        if(file=="trusted_take.py" && name=="assign" && line>=127 && line<=130)return new object[]{"trusted_take.py",line,"assign"};
        if(file=="trusted_take.py" && name=="close" && line>=132 && line<=135)return new object[]{"trusted_take.py",line,"close"};
        if(file=="job_observer.py" && name=="__init__" && line>=18 && line<=28)return new object[]{"job_observer.py",line,"__init__"};
        if(file=="job_observer.py" && name=="sample" && line>=30 && line<=49)return new object[]{"job_observer.py",line,"sample"};
        if(file=="job_observer.py" && name=="__init__" && line>=53 && line<=60)return new object[]{"job_observer.py",line,"__init__"};
        if(file=="job_observer.py" && name=="terminal" && line>=62 && line<=69)return new object[]{"job_observer.py",line,"terminal"};
        if(file=="job_observer.py" && name=="__call__" && line>=71 && line<=85)return new object[]{"job_observer.py",line,"__call__"};
        if(file=="job_observer.py" && name=="__init__" && line>=91 && line<=106)return new object[]{"job_observer.py",line,"__init__"};
        if(file=="job_observer.py" && name=="_check_child" && line>=108 && line<=113)return new object[]{"job_observer.py",line,"_check_child"};
        if(file=="job_observer.py" && name=="verify_suspended" && line>=115 && line<=128)return new object[]{"job_observer.py",line,"verify_suspended"};
        if(file=="job_observer.py" && name=="admit_worker" && line>=130 && line<=147)return new object[]{"job_observer.py",line,"admit_worker"};
        if(file=="job_observer.py" && name=="terminal" && line>=149 && line<=156)return new object[]{"job_observer.py",line,"terminal"};
        if(file=="job_observer.py" && name=="permit_once" && line>=158 && line<=166)return new object[]{"job_observer.py",line,"permit_once"};
        if(file=="ledger_writer.py" && name=="_run" && line>=25 && line<=119)return new object[]{"ledger_writer.py",line,"_run"};
        if(file=="ledger_writer.py" && name=="ledger_history" && line>=122 && line<=123)return new object[]{"ledger_writer.py",line,"ledger_history"};
        if(file=="ledger_writer.py" && name=="ledger_preview" && line>=126 && line<=127)return new object[]{"ledger_writer.py",line,"ledger_preview"};
        if(file=="ledger_writer.py" && name=="ledger_transition" && line>=130 && line<=132)return new object[]{"ledger_writer.py",line,"ledger_transition"};
        if(file=="ledger_writer.py" && name=="ledger_readback" && line>=135 && line<=136)return new object[]{"ledger_writer.py",line,"ledger_readback"};
        if(file=="t001_gate.py" && name=="receipts" && line>=21 && line<=81)return new object[]{"t001_gate.py",line,"receipts"};
        if(file=="t001_gate.py" && name=="check_phase" && line>=84 && line<=107)return new object[]{"t001_gate.py",line,"check_phase"};
        if(file=="t001_gate.py" && name=="observe" && line>=111 && line<=151)return new object[]{"t001_gate.py",line,"observe"};
        return null;
    }
    static byte[] Filter(byte[] buf){
        var row=Json.Deserialize<Dictionary<string,object>>(new UTF8Encoding(false,true).GetString(buf));
        Need(row.Count==3 && row["error"] is string && (row["code"]==null ||
             (row["code"] is int && (int)row["code"]>=0 && (int)row["code"]<=65535)));
        var error=Array.Find(Errors,x=>x==(string)row["error"])??"UnmappedError";
        var stack=new List<object>();
        bool known=false;
        foreach(object frame in (System.Collections.IEnumerable)row["stack"]){
            var f=(System.Collections.IList)frame;
            Need(f.Count==3 && f[0] is string && f[1] is int && (int)f[1]>0 && f[2] is string);
            object location=Frame((string)f[0],(int)f[1],(string)f[2]);
            if(location!=null)known=true;
            stack.Add(location);
        }
        Need(known);
        return Encoding.UTF8.GetBytes(Json.Serialize(new{error=error,code=row["code"],stack=stack})+"\n");
    }
    protected override void OnStart(string[] args){
        Need(args.Length==0 && Environment.MachineName=="DESKTOP-URC4GN2"
             && WindowsIdentity.GetCurrent().User.Value==Sid
             && File.ReadAllText(Path.Combine(Home,"task"))==TaskId);
        var acl=new PipeSecurity();
        acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(Sid),PipeAccessRights.FullControl,AccessControlType.Allow));
        acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null),
                          PipeAccessRights.ReadWrite|PipeAccessRights.Synchronize,AccessControlType.Allow));
        channel=LocalOperator(acl);
        timer=new Timer(delegate{Stop();},null,30000,Timeout.Infinite);
        new Thread(Receive){IsBackground=true}.Start();
    }
    void Receive(){
        try{
            channel.WaitForConnection();
            uint pid;
            Need(GetNamedPipeClientProcessId(channel.SafePipeHandle,out pid) && pid>0);
            Need(File.ReadAllText(Path.Combine(Home,"operator.pid"))==TaskId+" "+pid);
            var reply=Project();
            channel.Write(reply,0,reply.Length);
            channel.Flush();
            channel.WaitForPipeDrain();
        }catch(Exception){ExitCode=13;}
        finally{Stop();}
    }
    protected override void OnStop(){
        if(timer!=null)timer.Dispose();
        if(channel!=null)channel.Dispose();
    }
    public static void Main(string[] args){
        Need(args.Length==0);
        ServiceBase.Run(new Fault179{ServiceName="Multica179Supervisor",AutoLog=false});
    }
}
