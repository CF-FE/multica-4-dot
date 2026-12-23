// Single invocation under the existing virtual service account. Only signed
// native clients and the local administrator channel. No shell or TCP listener.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32.SafeHandles;

sealed class Take179 : ServiceBase {
    const string Sid="S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911";
    const string Service="Multica179Supervisor";
    const string Cert="ddf3768a31edcd2308c02390cb77398f513dfee85b8afcff886fb2ebbf8bf8f5";
    const string Data=@"C:\ProgramData\Multica179Supervisor";
    static readonly string Home=AppDomain.CurrentDomain.BaseDirectory;
    static readonly JavaScriptSerializer Json=new JavaScriptSerializer();
    static readonly DateTime Epoch=new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc);
    readonly Dictionary<char,NamedPipeServerStream> pipes=new Dictionary<char,NamedPipeServerStream>();
    readonly ManualResetEvent stopped=new ManualResetEvent(false);
    Process engine;
    Timer timer;
    string task;
    X509Certificate2 cert;
    [DllImport("kernel32")] static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe,out uint pid);
    [DllImport("kernel32")] static extern bool GetNamedPipeClientSessionId(SafePipeHandle pipe,out uint session);
    static string Hex(byte[] b){return BitConverter.ToString(b).Replace("-","").ToLowerInvariant();}
    static void Need(bool x){if(!x) throw new InvalidDataException();}
    static string Encode(object x){return Convert.ToBase64String(Encoding.UTF8.GetBytes(Json.Serialize(x)));}
    static string Line(Stream s) {
        var buf=new byte[65536];
        for(int i=0;i<buf.Length;i++){
            int b=s.ReadByte();
            if(b==10) return Encoding.ASCII.GetString(buf,0,i);
            Need(b>=32 && b<=126);
            buf[i]=(byte)b;
        }
        throw new InvalidDataException();
    }
    static void Send(Stream s,string value){
        Need(value.Length<65535);
        var b=Encoding.ASCII.GetBytes(value+"\n");s.Write(b,0,b.Length);s.Flush();
    }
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
            var handle=CreateNamedPipeW(@"\\.\pipe\Multica179.Take.operator",DUPLEX|OVERLAPPED|FIRST_INSTANCE,
                                         REJECT_REMOTE,1,65536,65536,0,ref sa);
            int error=Marshal.GetLastWin32Error();
            if(handle.IsInvalid){handle.Dispose();throw new System.ComponentModel.Win32Exception(error);}
            try{return new NamedPipeServerStream(PipeDirection.InOut,true,false,handle);}
            catch{handle.Dispose();throw;}
        }finally{bytes.Free();}
    }
    static NamedPipeServerStream Listen(string kind,bool privileged){
        var acl=new PipeSecurity();
        if(!privileged) acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.NetworkSid,null),
                        PipeAccessRights.FullControl,AccessControlType.Deny));
        acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(Sid),PipeAccessRights.FullControl,AccessControlType.Allow));
        IdentityReference client=privileged?(IdentityReference)new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null)
            :new NTAccount(Environment.MachineName,"admin");
        acl.AddAccessRule(new PipeAccessRule(client,PipeAccessRights.ReadWrite|PipeAccessRights.Synchronize,AccessControlType.Allow));
        if(privileged){Need(kind=="operator");return LocalOperator(acl);}
        return new NamedPipeServerStream("Multica179.Take."+kind,PipeDirection.InOut,1,
                     PipeTransmissionMode.Byte,PipeOptions.Asynchronous,65536,65536,acl);
    }
    string Accept(char kind) {
        var p=pipes[kind];p.WaitForConnection();
        uint pid,session;
        Need(GetNamedPipeClientProcessId(p.SafePipeHandle,out pid) && pid>0);
        Need(GetNamedPipeClientSessionId(p.SafePipeHandle,out session));
        if(kind=='M'){
            Need(File.ReadAllText(Path.Combine(Home,"operator.pid"))==task+" "+pid);
            Need(!File.Exists(Path.Combine(Home,"close")));
        }else{
            var bytes=new byte[32];
            using(var rng=RandomNumberGenerator.Create())rng.GetBytes(bytes);
            string nonce=Hex(bytes);
            // The manager is already reading M while the engine waits for Accept.
            var challenge=new{nonce=nonce,run=task,kind=kind=='P'?"writer":"worker",
                              client=pid,service=Process.GetCurrentProcess().Id};
            Send(pipes['M'],Encode(new object[]{"verify-local",challenge}));
            Need(Line(pipes['M'])==Encode(nonce));
            Send(p,Encode(challenge));
            var proof=Json.Deserialize<Dictionary<string,string>>(Encoding.UTF8.GetString(Convert.FromBase64String(Line(p))));
            string message=proof["message"];
            using(var rsa=cert.GetRSAPublicKey()){
                Need(rsa.VerifyData(Encoding.ASCII.GetBytes(message),Convert.FromBase64String(proof["signature"]),
                                    HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1));
            }
            string[] a=message.Split('\n');
            Need(a.Length==10 && a[0]=="multica.supervisor.identity/v1" && a[1]==nonce &&
                 a[2]=="e25be43b-82b6-419d-9085-bb5c5700b1af" && a[3]=="be3d81b3-9bbd-4b58-98f6-6180911cea96" &&
                 a[4]=="01a29102-9ef6-7976-830f-79c2f0d475af" && a[5]=="5e95d31e-f625-4197-be12-71920608e4ed" &&
                 a[6]=="43bd3542-b1bb-4ddf-811d-d685585d7c38" && a[7]==task && a[8]=="writer");
            var until=Epoch.AddSeconds(long.Parse(a[9]));var now=DateTime.UtcNow;
            Need(now<until && until<=now.AddSeconds(60) && until<=new DateTime(2027,1,3,3,41,0,DateTimeKind.Utc));
            Send(p,Encode(new{run=task,pid=pid}));
        }
        return Encode(new{run=task,pid=pid,session=session});
    }
    // Internal engine selects the peer. Clients cannot supply an operation
    // to the transport, select an executable, or read another peer's traffic.
    void Pump(){
        try{
            while(!stopped.WaitOne(0)){
                var line=engine.StandardOutput.ReadLine();
                if(line==null){engine.WaitForExit();Need(engine.ExitCode==0);return;}
                Need(line.Length>=2 && pipes.ContainsKey(line[0]));
                char peer=line[0];var pipe=pipes[peer];
                switch(line[1]){
                    case '+':engine.StandardInput.WriteLine(Accept(peer));break;
                    case '?':engine.StandardInput.WriteLine(Line(pipe));break;
                    case '!':Send(pipe,line.Substring(2));break;
                    default:throw new InvalidDataException();
                }
            }
        }catch(Exception ex){
            ExitCode=13;
            try{File.WriteAllText(Path.Combine(Data,task+".transport-fault"),ex.GetType().Name);}catch(IOException){ExitCode=14;}
        }finally{if(!stopped.WaitOne(0))Stop();}
    }
    protected override void OnStart(string[] args){
        Need(args.Length==0 && WindowsIdentity.GetCurrent().User.Value==Sid);
        task=Guid.ParseExact(File.ReadAllText(Path.Combine(Home,"task")).Trim(),"D").ToString();
        var b=File.ReadAllBytes(Path.Combine(Home,"dispatch.cer"));
        using(var h=SHA256.Create())Need(Hex(h.ComputeHash(b))==Cert);
        cert=new X509Certificate2(b);
        using(new FileStream(Path.Combine(Data,task+".once"),FileMode.CreateNew,FileAccess.Write,FileShare.None,4096,FileOptions.WriteThrough)){}
        pipes.Add('M',Listen("operator",true));pipes.Add('P',Listen("writer",false));pipes.Add('W',Listen("worker",false));
        var info=new ProcessStartInfo(Path.Combine(Home,@"runtime\python.exe"),
                   "-IBS \""+Path.Combine(Home,"take_server.py")+"\" "+task);
        info.WorkingDirectory=Home;info.UseShellExecute=false;
        info.RedirectStandardOutput=info.RedirectStandardInput=true;
        info.EnvironmentVariables.Clear();
        info.EnvironmentVariables["SystemRoot"]=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        info.EnvironmentVariables["PATH"]=Environment.SystemDirectory;
        engine=Process.Start(info);engine.StandardInput.AutoFlush=true;
        timer=new Timer(delegate { Stop(); },null,1500000,Timeout.Infinite);
        new Thread(Pump){IsBackground=true}.Start();
    }
    protected override void OnStop(){
        stopped.Set();
        if(timer!=null)timer.Dispose();
        foreach(var p in pipes.Values)p.Dispose();
        if(engine!=null && !engine.WaitForExit(3000)){engine.Kill();engine.WaitForExit(5000);}
        if(cert!=null)cert.Dispose();
    }
    // Metadata from the system process table, never from a worker-supplied command.
    public static void Main(string[] args){
        if(args.Length==2 && args[0]=="threads"){
            Need(WindowsIdentity.GetCurrent().User.Value==Sid);
            var rows=new List<object>();
            using(var p=Process.GetProcessById(int.Parse(args[1]))){
                foreach(ProcessThread t in p.Threads){
                    bool waiting=t.ThreadState==System.Diagnostics.ThreadState.Wait;
                    rows.Add(new{thread=t.Id,state=t.ThreadState.ToString(),
                             reason=waiting?t.WaitReason.ToString():""});
                }
            }
            Console.WriteLine(Json.Serialize(rows));return;
        }
        Need(args.Length==0);
        ServiceBase.Run(new Take179{ServiceName=Service,AutoLog=false});
    }
}
