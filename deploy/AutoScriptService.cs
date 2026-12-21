// .NET Framework Windows service host. Runs the same Python role as the CLI.
// A normal SCM stop requests a cooperative drain and never kills a game process.
using System;
using System.Diagnostics;
using System.IO;
using System.ServiceProcess;
using System.Threading;

sealed class AutoScriptService : ServiceBase
{
    readonly string python, root, state, role;
    readonly bool managed;
    Process child;
    volatile bool stopping;

    AutoScriptService(string[] args)
    {
        ServiceName = args[0];
        python = Path.GetFullPath(args[1]);
        root = Path.GetFullPath(args[2]);
        state = Path.GetFullPath(args[3]);
        role = args[4];
        managed = args.Length == 6 && args[5] == "--allow-run";
        if ((role != "master" && role != "node") || !File.Exists(python) ||
            !File.Exists(Path.Combine(state, "cluster.sqlite3")) ||
            !File.Exists(Path.Combine(root, "autoscript_host", "cluster", "__main__.py")))
            throw new ArgumentException("Invalid service configuration");
        CanShutdown = true;
    }

    protected override void OnStart(string[] args)
    {
        stopping = false;
        var info = new ProcessStartInfo(python, "-B -m autoscript_host.cluster " + role +
            " --home \"" + state + "\"" + (managed ? " --allow-run" : ""));
        info.WorkingDirectory = root;
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.EnvironmentVariables["PYTHONUTF8"] = "1";
        info.EnvironmentVariables["PYTHONPATH"] = Path.Combine(root, "src");
        child = Process.Start(info);
        child.Exited += (s, e) => {
            if (!stopping) {
                if (child.ExitCode != 0) Environment.Exit(1);
                else Stop();
            }
        };
        child.EnableRaisingEvents = true;
    }

    protected override void OnStop()
    {
        stopping = true;
        if (child == null || child.HasExited) return;
        string marker = Path.Combine(state, "STOP");
        while (!child.HasExited) {
            File.WriteAllText(marker, "");
            RequestAdditionalTime(15000);
            child.WaitForExit(4000);
        }
    }

    protected override void OnShutdown() { OnStop(); }

    static void Main(string[] args)
    {
        if (args.Length < 5 || args.Length > 6) throw new ArgumentException("Expected service name, Python, project, state and role");
        var service = new AutoScriptService(args);
        if (args.Length == 6 && args[5] == "--check") return;
        ServiceBase.Run(service);
    }
}
