// One maintenance ceremony. No command channel, model, business quota or caller data.
using System;
using System.IO;
using System.ServiceProcess;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Threading;

sealed class VerifyService : ServiceBase {
    const string Name179 = "Multica179Supervisor";
    const string Sid = "S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911";
    const string Root = @"C:\ProgramData\Multica179Supervisor";
    const string FileName = Root + @"\supervision.sqlite3";
    const string Native = @"C:\Windows\System32\winsqlite3.dll";
    const string Schema = @"CREATE TABLE supervision (
    window_id TEXT PRIMARY KEY NOT NULL, identity BLOB NOT NULL,
    branch TEXT NOT NULL CHECK(branch IN ('start','sealed')),
    dispatched INTEGER NOT NULL DEFAULT 0 CHECK(dispatched IN (0,1)),
    proof BLOB, pin TEXT, CHECK((proof IS NULL) = (pin IS NULL)))";

    [DllImport(Native, CallingConvention=CallingConvention.Cdecl)]
    static extern int sqlite3_open_v2(string file, out IntPtr db, int flags, IntPtr vfs);
    [DllImport(Native, CallingConvention=CallingConvention.Cdecl)]
    static extern int sqlite3_exec(IntPtr db, string sql, IntPtr callback, IntPtr data, IntPtr error);
    [DllImport(Native, CallingConvention=CallingConvention.Cdecl)]
    static extern int sqlite3_close(IntPtr db);

    static void Need(bool value) {
        if (!value) throw new InvalidOperationException("Verification refused");
    }
    static void Sql(IntPtr db, string sql, int expected=0) {
        Need(sqlite3_exec(db,sql,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero)==expected);
    }
    static IntPtr Open(int flags) {
        IntPtr db;
        Need(sqlite3_open_v2(FileName,out db,flags,IntPtr.Zero)==0);
        return db;
    }
    static void CheckAcl(string path, bool directory) {
        Need((File.GetAttributes(path)&FileAttributes.ReparsePoint)==0);
        FileSystemSecurity acl = directory ? (FileSystemSecurity)Directory.GetAccessControl(path) : File.GetAccessControl(path);
        string owner = acl.GetOwner(typeof(SecurityIdentifier)).Value;
        Need(owner==Sid || (directory && owner=="S-1-5-32-544"));
        bool writer=false;
        foreach (FileSystemAccessRule rule in acl.GetAccessRules(true,true,typeof(SecurityIdentifier))) {
            string id=rule.IdentityReference.Value;
            Need(rule.AccessControlType==AccessControlType.Allow);
            if (id==Sid && (rule.FileSystemRights & FileSystemRights.Modify)==FileSystemRights.Modify) writer=true;
            if (id==Sid || id=="S-1-5-18") continue;
            Need(directory && id=="S-1-5-32-544" && (rule.FileSystemRights & ~(FileSystemRights.ReadAndExecute | FileSystemRights.Synchronize))==0);
        }
        Need(writer);
    }
    static void Check() {
        Need(DateTime.UtcNow < new DateTime(2027,1,3,3,41,0,DateTimeKind.Utc));
        using (var me=WindowsIdentity.GetCurrent()) {
            Need(me.User.Value==Sid && !new WindowsPrincipal(me).IsInRole(WindowsBuiltInRole.Administrator));
        }
        CheckAcl(Root,true);
        Need(Directory.GetFileSystemEntries(Root).Length==0);
        IntPtr a=Open(6);
        try {
            CheckAcl(FileName,false);
            Sql(a,"PRAGMA synchronous=FULL;BEGIN IMMEDIATE;"+Schema+";PRAGMA user_version=1;COMMIT;");
            // Never commit a synthetic window. Both handles refer to the actual service database.
            Sql(a,"BEGIN IMMEDIATE;");
            IntPtr b=Open(2);
            try { Sql(b,"BEGIN IMMEDIATE;",5); } finally { Need(sqlite3_close(b)==0); }
            const string fixture="INSERT INTO supervision(window_id,identity,branch) VALUES('verification-only',X'00','sealed');";
            Sql(a,fixture);
            Sql(a,fixture,19);
            Sql(a,"ROLLBACK;");
        } finally { Need(sqlite3_close(a)==0); }
        IntPtr read=Open(1);
        try {
            Sql(read,"CREATE TEMP TABLE verify(ok INTEGER CHECK(ok=1));"+
                     "INSERT INTO verify SELECT (SELECT user_version FROM pragma_user_version)=1 AND "+
                     "(SELECT count(*) FROM supervision)=0 AND (SELECT integrity_check FROM pragma_integrity_check)='ok';");
        } finally { Need(sqlite3_close(read)==0); }
        CheckAcl(FileName,false);
    }
    Timer watchdog;
    protected override void OnStop() { if (watchdog != null) watchdog.Dispose(); }
    VerifyService() { ServiceName=Name179; AutoLog=false; }
    protected override void OnStart(string[] args) {
        Need(args.Length==0);
        Check();
        watchdog = new Timer(delegate { Stop(); }, null, 60000, Timeout.Infinite);
        // SCM reports running only after the authenticated checks. No business handler.
    }
    public static void Main() { ServiceBase.Run(new VerifyService()); }
}
