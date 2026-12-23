// Single-use containment test. No workstation data, model, caller command, token or network.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;

sealed class Isolation179 : ServiceBase {
    const string Name179="Multica179Supervisor";
    const string Sid="S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911";
    const string Dir=@"C:\Program Files\T001IsolationV2";
    const string Exe=Dir+@"\Isolation179.exe";
    const string Test=@"C:\ProgramData\T001IsolationV2";
    const string Output=Test+@"\out";
    const string Evidence=Test+@"\proof";
    const string Input="T001_000_089.synthetic.noaudio.v1";
    const string Dummy="synthetic-ignored";
    static readonly IntPtr Self=new IntPtr(-1);
    readonly ManualResetEvent stop=new ManualResetEvent(false);
    Thread thread;
    Timer watchdog;
    string step="init";

    [StructLayout(LayoutKind.Sequential)] struct Group {public IntPtr sid; public uint attributes;}
    [StructLayout(LayoutKind.Sequential)] struct PI {public IntPtr process,thread;public uint pid,tid;}
    [StructLayout(LayoutKind.Sequential)] struct Startup {
        public int cb;
        public IntPtr reserved,desktop,title;
        public int x,y,w,h,cols,rows,fill,flags;
        public short show,extra;
        public IntPtr bytes,input,output,error,list;
    }
    [StructLayout(LayoutKind.Sequential)] struct Limits {
        public long cpu,job;
        public uint flags;
        public UIntPtr low,high;
        public uint active;
        public UIntPtr affinity;
        public uint priority,scheduling;
        public ulong a,b,c,d,e,f;
        public UIntPtr processMem,jobMem,peak,jobPeak;
    }
    [DllImport("advapi32",SetLastError=true)] static extern bool OpenProcessToken(IntPtr p,uint rights,out IntPtr token);
    [DllImport("advapi32",SetLastError=true)] static extern bool CreateRestrictedToken(IntPtr token,uint flags,uint nd,IntPtr ds,uint np,IntPtr privs,uint nr,[In]Group[] groups,out IntPtr restricted);
    [DllImport("advapi32")] static extern bool IsTokenRestricted(IntPtr token);
    [DllImport("advapi32",SetLastError=true,CharSet=CharSet.Unicode)]
    static extern bool CreateProcessAsUserW(IntPtr token,string exe,StringBuilder command,IntPtr pa,IntPtr ta,bool inherit,uint flags,IntPtr env,string cwd,ref Startup si,out PI pi);
    [DllImport("kernel32",SetLastError=true)] static extern bool InitializeProcThreadAttributeList(IntPtr list,int count,int flags,ref IntPtr bytes);
    [DllImport("kernel32",SetLastError=true)] static extern bool UpdateProcThreadAttribute(IntPtr list,uint flags,IntPtr kind,ref IntPtr value,IntPtr size,IntPtr previous,IntPtr ret);
    [DllImport("kernel32")] static extern void DeleteProcThreadAttributeList(IntPtr list);
    [DllImport("kernel32",SetLastError=true)] static extern IntPtr CreateJobObjectW(IntPtr attr,IntPtr name);
    [DllImport("kernel32",SetLastError=true)] static extern bool SetInformationJobObject(IntPtr h,int kind,ref Limits l,int n);
    [StructLayout(LayoutKind.Sequential)] struct Accounting {
        public long totalUser,totalKernel,periodUser,periodKernel;
        public uint faults,total,active,terminated;
    }
    [DllImport("kernel32",SetLastError=true)] static extern bool QueryInformationJobObject(IntPtr h,int kind,out Accounting info,int n,out uint returned);
    [DllImport("kernel32",SetLastError=true)] static extern bool IsProcessInJob(IntPtr p,IntPtr h,out bool yes);
    [DllImport("kernel32",SetLastError=true,CharSet=CharSet.Unicode)] static extern bool QueryFullProcessImageNameW(IntPtr p,int flags,StringBuilder path,ref int len);
    [DllImport("kernel32",SetLastError=true)] static extern uint ResumeThread(IntPtr h);
    [DllImport("kernel32",SetLastError=true)] static extern bool TerminateJobObject(IntPtr h,uint exit);
    [DllImport("kernel32",SetLastError=true)] static extern bool GetExitCodeProcess(IntPtr h,out uint code);
    [DllImport("kernel32",SetLastError=true)] static extern uint WaitForSingleObject(IntPtr h,uint ms);
    [DllImport("kernel32",SetLastError=true)] static extern bool CloseHandle(IntPtr h);
    [DllImport("kernel32",SetLastError=true)] static extern bool GetHandleInformation(IntPtr h,out uint flags);
    [DllImport("kernel32",SetLastError=true)] static extern bool ProcessIdToSessionId(uint id,out uint session);

    static void Check(bool ok,string what) { if(!ok)throw new InvalidDataException(what); }
    static void Native(bool ok,string what) { if(!ok)throw new Win32Exception(Marshal.GetLastWin32Error(),what); }
    static void Close(ref IntPtr h) {
        if(h==IntPtr.Zero)return;
        Native(CloseHandle(h),"close");h=IntPtr.Zero;
    }
    static string Hash(byte[] b) {using(var sha=SHA256.Create())return BitConverter.ToString(sha.ComputeHash(b)).Replace("-","").ToLowerInvariant();}
    static string Hash(string s){return Hash(Encoding.ASCII.GetBytes(s));}
    static string Read(string path) {return File.ReadAllText(path,Encoding.ASCII);}
    static void Write(string path,string data) {
        using(var f=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
            var b=Encoding.ASCII.GetBytes(data);f.Write(b,0,b.Length);f.Flush(true);
        }
    }
    static void Identity(bool restricted) {
        using(var id=WindowsIdentity.GetCurrent()){
            Check(id.User.Value==Sid && !new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator),"identity");
            Check(IsTokenRestricted(id.Token)==restricted,"restriction");
        }
        Check(Environment.Is64BitProcess && Process.GetCurrentProcess().SessionId==0 &&
              String.Equals(Process.GetCurrentProcess().MainModule.FileName,Exe,StringComparison.OrdinalIgnoreCase),"session");
    }
    static IntPtr Limited() {
        IntPtr token=IntPtr.Zero,result=IntPtr.Zero;
        Group[] groups=new Group[3];
        string[] ids={"S-1-1-0","S-1-5-32-545","S-1-5-12"};
        try {
            Native(OpenProcessToken(Self,0x18b,out token),"own_token");
            for(int i=0;i<groups.Length;i++) {
                var sid=new SecurityIdentifier(ids[i]);
                var b=new byte[sid.BinaryLength];sid.GetBinaryForm(b,0);
                groups[i].sid=Marshal.AllocHGlobal(b.Length);
                Marshal.Copy(b,0,groups[i].sid,b.Length);
            }
            Native(CreateRestrictedToken(token,1,0,IntPtr.Zero,0,IntPtr.Zero,3,groups,out result),"limited_token");
            Check(IsTokenRestricted(result),"not_limited");
            return result;
        } finally {
            foreach(var g in groups)if(g.sid!=IntPtr.Zero)Marshal.FreeHGlobal(g.sid);
            Close(ref token);
        }
    }
    static void Denied(string path,FileAccess mode) {
        try {using(var f=File.Open(path,FileMode.Open,mode,FileShare.ReadWrite)){}}
        catch(UnauthorizedAccessException) {return;}
        throw new InvalidDataException("unrestricted_mock");
    }
    static int Child(string[] args) {
        int stage=1;
        try {
            Identity(true);
            stage=2;
            Check(args.Length==2 && Guid.ParseExact(args[1],"N").ToString("N")==args[1],"nonce");
            Write(Output+"\\"+args[1]+".entered",Hash(Input));
            stage=3;
            Check(Environment.GetEnvironmentVariable("T001_PARENT_ONLY")==null &&
                  Environment.GetEnvironmentVariable("MULTICA_TOKEN")==null &&
                  Environment.GetEnvironmentVariable("MULTICA_TASK_ENV_FILE")==null,"environment");
            foreach(string s in new[]{"ledger.mock","credential.mock"}) {
                stage++; Denied(Test+"\\"+s,FileAccess.Read);
                stage++; Denied(Test+"\\"+s,FileAccess.Write);
            }
            stage=8;
            Check(Read(Test+@"\input.txt")==Input,"input");
            stage=9;
            string proof=args[1]+" "+Process.GetCurrentProcess().Id+" "+Hash(Input)+" limited deny-rw";
            Write(Output+"\\"+args[1],proof);
            return 0;
        }catch(Exception e){return (stage<<16)|(e.HResult&65535);}
    }
    static uint Counts(IntPtr job,uint active,uint total=1) {
        int size=Marshal.SizeOf(typeof(Accounting));
        Check(size==48 && Marshal.OffsetOf(typeof(Accounting),"total").ToInt32()==36 &&
              Marshal.OffsetOf(typeof(Accounting),"active").ToInt32()==40,"accounting_layout");
        Accounting info;uint returned;
        Native(QueryInformationJobObject(job,1,out info,size,out returned),"counts_"+active);
        Check(returned==size && info.total==total && info.active==active,"tree_"+active);
        return returned;
    }
    static void AssertAbsent(string path){
        try {File.GetAttributes(path);}
        catch(FileNotFoundException){return;}
        throw new InvalidDataException("unexpected_output");
    }
    static void Permit(string challenge,string reply){
        Check(reply=="permit "+Hash(challenge),"different_job");
    }
    void Case(IntPtr token,string test,string binary) {
        step=test;
        IntPtr job=IntPtr.Zero,list=IntPtr.Zero,env=IntPtr.Zero;
        bool initialized=false;
        PI pi=new PI();
        string nonce=Guid.NewGuid().ToString("N"),output=Output+"\\"+nonce;
        AssertAbsent(output);
        try {
            job=CreateJobObjectW(IntPtr.Zero,IntPtr.Zero);Native(job!=IntPtr.Zero,"job");
            var lim=new Limits{flags=0x2008,active=1};
            Native(SetInformationJobObject(job,9,ref lim,Marshal.SizeOf(typeof(Limits))),"limits");
            IntPtr size=IntPtr.Zero;
            InitializeProcThreadAttributeList(IntPtr.Zero,1,0,ref size);
            Check(size.ToInt64()>0 && size.ToInt64()<65536,"attribute_size");
            list=Marshal.AllocHGlobal(size);
            Native(InitializeProcThreadAttributeList(list,1,0,ref size),"attributes");
            initialized=true;
            Native(UpdateProcThreadAttribute(list,0,new IntPtr(0x2000d),ref job,new IntPtr(IntPtr.Size),IntPtr.Zero,IntPtr.Zero),"job_at_create");
            Startup si=new Startup{cb=Marshal.SizeOf(typeof(Startup)),list=list};
            string block=@"SystemRoot=C:\Windows"+"\0"+@"TEMP="+Output+"\0"+@"TMP="+Output+"\0"+@"windir=C:\Windows"+"\0\0";
            env=Marshal.StringToHGlobalUni(block);
            var cmd=new StringBuilder("\""+Exe+"\" child "+nonce);
            Native(CreateProcessAsUserW(token,Exe,cmd,IntPtr.Zero,IntPtr.Zero,false,0x08080404,env,Dir,ref si,out pi),"restricted_create");
            bool inside;
            Native(IsProcessInJob(pi.process,job,out inside),"membership");Check(inside,"foreign_job");
            uint session;
            Native(ProcessIdToSessionId(pi.pid,out session),"session_query");Check(session==0,"foreign_session");
            var path=new StringBuilder(512);int length=path.Capacity;
            Native(QueryFullProcessImageNameW(pi.process,0,path,ref length),"image");
            Check(String.Equals(path.ToString(),Exe,StringComparison.OrdinalIgnoreCase),"foreign_image");
            Counts(job,1);
            string challenge=nonce+" "+pi.pid+" "+pi.tid+" "+Hash(Input)+" "+binary;
            Check(WaitForSingleObject(pi.process,100)==258,"early_exit");
            AssertAbsent(output);
            if(test=="deny"){
                // Same process and binary, different input binding. Reject before ResumeThread.
                bool rejected=false;
                try {Permit(challenge,"permit "+Hash(challenge.Replace(Hash(Input),Hash("different"))));}
                catch(InvalidDataException){rejected=true;}
                Check(rejected,"replacement");
                Native(TerminateJobObject(job,61),"deny");
            }else if(test=="disconnect"){
                // Last service handle disappears before the authorization round trip.
                Close(ref job);
            }else{
                Write(Evidence+@"\challenge",challenge);
                var limit=Stopwatch.StartNew();
                while(!File.Exists(Dir+@"\permit")){
                    Check(!stop.WaitOne(50) && limit.ElapsedMilliseconds<18000,"permit_timeout");
                }
                Permit(challenge,Read(Dir+@"\permit"));
                Check(!stop.WaitOne(0) && Hash(File.ReadAllBytes(Exe))==binary &&
                      Read(Test+@"\input.txt")==Input && WaitForSingleObject(pi.process,0)==258,"changed");
                Counts(job,1);AssertAbsent(output);
                Native(ResumeThread(pi.thread)==1,"resume");
            }
            Check(WaitForSingleObject(pi.process,8000)==0,"exit_timeout");
            uint code;Native(GetExitCodeProcess(pi.process,out code),"exit_code");
            if(job!=IntPtr.Zero)Counts(job,0);
            if(test=="permit"){
                Check(code==0 && Read(output+".entered")==Hash(Input),"child_stage_"+(code>>16)+"_error_"+(code&65535));
                Check(Read(output)==nonce+" "+pi.pid+" "+Hash(Input)+" limited deny-rw","proof");
            }else{
                AssertAbsent(output);AssertAbsent(output+".entered");
                Check(test=="deny"?code==61:code!=259,"denied_exit");
            }
            Write(Evidence+"\\"+test+".ok",challenge+" exit="+code+
                  (job==IntPtr.Zero?" single_process_exited":" active=0"));
        } finally {
            if(initialized)DeleteProcThreadAttributeList(list);
            if(list!=IntPtr.Zero)Marshal.FreeHGlobal(list);
            if(env!=IntPtr.Zero)Marshal.FreeHGlobal(env);
            Close(ref job);
            if(pi.process!=IntPtr.Zero)Check(WaitForSingleObject(pi.process,5000)==0,"cleanup_timeout");
            Close(ref pi.thread);Close(ref pi.process);
        }
    }
    void TestOnce(){
        IntPtr token=IntPtr.Zero;
        try {
            Identity(false);
            Check(DateTime.UtcNow<new DateTime(2027,1,3,3,41,0,DateTimeKind.Utc),"expired");
            Write(Evidence+@"\once",Guid.NewGuid().ToString("N"));
            Environment.SetEnvironmentVariable("T001_PARENT_ONLY",Dummy);
            using(var binary=new FileStream(Exe,FileMode.Open,FileAccess.Read,FileShare.Read))
            using(var input=new FileStream(Test+@"\input.txt",FileMode.Open,FileAccess.Read,FileShare.Read)){
                string hash=Hash(File.ReadAllBytes(Exe));
                Check(Read(Test+@"\input.txt")==Input,"wrong_test_input");
                foreach(string name in new[]{"ledger.mock","credential.mock"}){
                    string path=Test+"\\"+name;
                    Check(Read(path)==Dummy,"missing_mock");
                    using(var file=File.Open(path,FileMode.Open,FileAccess.ReadWrite,FileShare.ReadWrite)){
                        uint flags;
                        Native(GetHandleInformation(file.SafeFileHandle.DangerousGetHandle(),out flags),"inheritance");
                        Check((flags&1)==0,"inheritable");
                    }
                }
                token=Limited();
                foreach(string test in new[]{"deny","disconnect","permit"}){
                    Check(!stop.WaitOne(0),"cancelled");
                    Case(token,test,hash);
                }
                Close(ref token);
                Write(Evidence+@"\done",hash);
            }
        } catch(Exception e) {
            var native=e as Win32Exception;
            Write(Evidence+@"\failed",step+" "+e.GetType().Name+" "+e.Message+" "+(native==null?e.HResult:native.NativeErrorCode));
        } finally {Close(ref token);}
    }
    protected override void OnStart(string[] args){
        watchdog=new Timer(delegate { stop.Set();Stop(); },null,50000,Timeout.Infinite);
        thread=new Thread(TestOnce){IsBackground=true};thread.Start();
    }
    protected override void OnStop(){
        stop.Set();
        if(thread!=null && !thread.Join(14000))Environment.FailFast("isolation test timeout");
        if(watchdog!=null)watchdog.Dispose();
    }
#if COUNT_PROBE
    [DllImport("kernel32",SetLastError=true,EntryPoint="QueryInformationJobObject")]
    static extern bool Legacy(IntPtr job,int kind,[Out]byte[] data,int n,IntPtr ignored);
    static int Main(){
        IntPtr job=CreateJobObjectW(IntPtr.Zero,IntPtr.Zero);
        Native(job!=IntPtr.Zero,"private_empty_job");
        try {
            bool old=Legacy(job,1,new byte[64],64,IntPtr.Zero);
            int error=Marshal.GetLastWin32Error();
            uint returned=Counts(job,0,0);
            Console.WriteLine("legacy64={0} error={1} size={2} returned={3} total=0 active=0",
                old,error,Marshal.SizeOf(typeof(Accounting)),returned);
            return !old && error==24 ? 0 : 1;
        }finally{Close(ref job);}
    }
#else
    static int Main(string[] args){
        if(args.Length!=0)return Child(args);
        ServiceBase.Run(new Isolation179{ServiceName=Name179,AutoLog=false});
        return 0;
    }
#endif
}
