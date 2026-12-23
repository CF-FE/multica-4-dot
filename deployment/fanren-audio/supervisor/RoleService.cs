// Native Run identity gate for 179. No recording, quota, process or input commands.
using System;
using System.IO;
using System.IO.Pipes;
using System.Text;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Principal;
using System.ServiceProcess;
using System.Threading;

sealed partial class RoleService : ServiceBase {
    const string Service = "Multica179Supervisor";
    const string Audience = "multica.supervisor.identity/v1";
    const string Pipe = "Multica179.Identity.v1";
    const string Data = @"C:\ProgramData\Multica179Supervisor";
    const string Cert = "ddf3768a31edcd2308c02390cb77398f513dfee85b8afcff886fb2ebbf8bf8f5";
    const string Workspace = "e25be43b-82b6-419d-9085-bb5c5700b1af";
    const string Project = "be3d81b3-9bbd-4b58-98f6-6180911cea96";
    const string Issue = "01a29102-9ef6-7976-830f-79c2f0d475af";
    const string Runtime = "43bd3542-b1bb-4ddf-811d-d685585d7c38";
    const string Writer = "5e95d31e-f625-4197-be12-71920608e4ed";
    const string Reader = "3ecb3d77-80eb-41f6-9e0f-ca80e67fdf66";
    static readonly DateTime End = new DateTime(2027,1,3,3,41,0,DateTimeKind.Utc);
    static readonly DateTime Epoch = new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc);
    static readonly SecurityIdentifier Sid = (SecurityIdentifier)new NTAccount(@"NT SERVICE\"+Service).Translate(typeof(SecurityIdentifier));
    static readonly SecurityIdentifier Admin = new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null);
    readonly ManualResetEvent stop = new ManualResetEvent(false);
    NamedPipeServerStream server;
    Thread loop;
    X509Certificate2 certificate;
    static string Hex(byte[] b) { return BitConverter.ToString(b).Replace("-","").ToLowerInvariant(); }
    static string Hash(byte[] b) { using(var h=SHA256.Create()) return Hex(h.ComputeHash(b)); }
    static void Require(bool ok) { if (!ok) throw new InvalidDataException(); }

    // The only client input is the signed identity response. One fresh nonce per connection.
    void Exchange() {
        byte[] random=new byte[32];
        using(var rng=RandomNumberGenerator.Create()) rng.GetBytes(random);
        string nonce=Hex(random);
        byte[] challenge=Encoding.ASCII.GetBytes(nonce);
        server.Write(challenge,0,challenge.Length);
        byte[] buf=new byte[1400];
        int used=0;
        DateTime deadline=DateTime.UtcNow.AddSeconds(25);
        do {
            Require(used<buf.Length);
            var pending=server.BeginRead(buf,used,buf.Length-used,null,null);
            using (var wait=pending.AsyncWaitHandle) {
                int ms=Math.Max(0,(int)(deadline-DateTime.UtcNow).TotalMilliseconds);
                if (WaitHandle.WaitAny(new WaitHandle[]{stop,wait},ms)!=1) throw new System.TimeoutException();
                int n=server.EndRead(pending);
                Require(n>0);
                used+=n;
            }
        } while(buf[used-1]!=10);
        string[] parts=Encoding.ASCII.GetString(buf,0,used-1).Split('.');
        Require(parts.Length==2);
        byte[] message=Convert.FromBase64String(parts[0]);
        using (var rsa=certificate.GetRSAPublicKey()) {
            Require(rsa.VerifyData(message,Convert.FromBase64String(parts[1]),HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1));
        }
        string[] a=Encoding.ASCII.GetString(message).Split('\n');
        Guid run;
        long expiry;
        Require(a.Length==10 && a[0]==Audience && a[1]==nonce && a[2]==Workspace && a[3]==Project &&
            a[4]==Issue && a[6]==Runtime && Guid.TryParseExact(a[7],"D",out run) &&
            ((a[8]=="reader" && a[5]==Reader) || (a[8]=="writer" && a[5]==Writer)));
        Require(long.TryParse(a[9],out expiry));
        DateTime until=Epoch.AddSeconds(expiry), now=DateTime.UtcNow;
        Require(now<until && until<=now.AddSeconds(60) && until<=End && now<deadline && !stop.WaitOne(0));
        string hash=Hash(message);
#if T001
        ObservePlan(a,hash,until);
#else
        byte[] receipt=Encoding.ASCII.GetBytes(String.Join(" ",a[7],a[5],a[8],a[9],hash,"identity-only"));
        var acl=new FileSecurity();
        acl.SetAccessRuleProtection(true,false);
        acl.AddAccessRule(new FileSystemAccessRule(Sid,FileSystemRights.Modify,AccessControlType.Allow));
        acl.AddAccessRule(new FileSystemAccessRule(Admin,FileSystemRights.Read,AccessControlType.Allow));
        using(var f=new FileStream(Path.Combine(Data,"identity-"+a[7]+".txt"),FileMode.CreateNew,
              FileSystemRights.Write,FileShare.None,4096,FileOptions.WriteThrough,acl)) {
            f.Write(receipt,0,receipt.Length);
            f.Flush(true);
        }
        server.Write(receipt,0,receipt.Length);
        var ack=server.BeginRead(buf,0,1,null,null);
        using(var wait=ack.AsyncWaitHandle) {
            if(WaitHandle.WaitAny(new WaitHandle[]{stop,wait},2000)==1) server.EndRead(ack);
        }
#endif
    }
    NamedPipeServerStream Listener() {
        var acl=new PipeSecurity();
        acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.NetworkSid,null),
                       PipeAccessRights.FullControl,AccessControlType.Deny));
        acl.AddAccessRule(new PipeAccessRule(Sid,PipeAccessRights.FullControl,AccessControlType.Allow));
        acl.AddAccessRule(new PipeAccessRule(new NTAccount(Environment.MachineName,"admin"),
                       PipeAccessRights.ReadWrite|PipeAccessRights.Synchronize,AccessControlType.Allow));
        return new NamedPipeServerStream(Pipe,PipeDirection.InOut,1,PipeTransmissionMode.Byte,
                       PipeOptions.Asynchronous,2048,2048,acl);
    }
    void Listen() {
        while(!stop.WaitOne(0) && DateTime.UtcNow<End) {
            try {
                var pending=server.BeginWaitForConnection(null,null);
                using(var wait=pending.AsyncWaitHandle) {
                    if(WaitHandle.WaitAny(new WaitHandle[]{stop,wait},Math.Max(0,(int)(End-DateTime.UtcNow).TotalMilliseconds))!=1) break;
                    server.EndWaitForConnection(pending);
                }
                Exchange();
            } catch (Exception e) {
                if(stop.WaitOne(0)) break;
                if(!(e is IOException || e is FormatException || e is InvalidDataException ||
                     e is CryptographicException || e is System.TimeoutException)) { ExitCode=13;break; }
            } finally {
                if(!stop.WaitOne(0)) {
                    server.Dispose();
                    if(DateTime.UtcNow<End) server=Listener();
                }
            }
        }
        if(!stop.WaitOne(0)) Stop();
    }
    protected override void OnStart(string[] args) {
        Require(args.Length==0 && DateTime.UtcNow<End && Sid.Equals(WindowsIdentity.GetCurrent().User));
        Require((File.GetAttributes(Data)&FileAttributes.ReparsePoint)==0);
        byte[] cert=File.ReadAllBytes(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"dispatch.cer"));
        Require(Hash(cert)==Cert);
        certificate=new X509Certificate2(cert);
#if T001
        ArmPlan();
#endif
        server=Listener();
        loop=new Thread(Listen);loop.IsBackground=true;loop.Start();
    }
    protected override void OnStop() {
        stop.Set();
        if(server!=null) server.Dispose();
        if(loop!=null && Thread.CurrentThread!=loop) loop.Join(3000);
    }
    public static void Main() { ServiceBase.Run(new RoleService{ServiceName=Service,AutoLog=false}); }
}
