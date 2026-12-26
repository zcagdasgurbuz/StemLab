using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

// Source builds use StemLab.cmd. Portable builds only use the bundled runtime.
internal static class Launcher
{
    [STAThread]
    static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string log = Path.Combine(root, "Cache", "launcher.log");
#if PORTABLE
        bool silent = args.Length == 1 && args[0] == "--self-test";
        string script = silent ? "portable_check.py" : "desktop.py";
        string command = @"runtime\python.exe -I -B -X utf8 backend\" + script;
#else
        bool silent = args.Length == 1 && args[0] == "--build-only";
        string command = "StemLab.cmd" + (silent ? " --build-only" : "");
#endif
        try
        {
#if PORTABLE
            if (!File.Exists(Path.Combine(root, "runtime", "python.exe")) ||
                !File.Exists(Path.Combine(root, "frontend", "mixer.js")))
                throw new Exception("Extract the entire StemLab ZIP before running StemLab.exe.");
#endif
            Directory.CreateDirectory(Path.GetDirectoryName(log));
            var start = new ProcessStartInfo
            {
                FileName = Path.Combine(Environment.SystemDirectory, "cmd.exe"),
                WorkingDirectory = root,
                Arguments = "/d /c " + command + " > Cache\\launcher.log 2>&1",
                UseShellExecute = false,
                CreateNoWindow = true
            };
            start.EnvironmentVariables["STEMLAB_NO_PAUSE"] = "1";
            using (var process = Process.Start(start))
            {
                process.WaitForExit();
                if (process.ExitCode == 0) return 0;
            }
            throw new Exception("StemLab exited with an error. Check whether it is already open.\n\nDetails in " + log);
        }
        catch (Exception error)
        {
            if (!silent)
                MessageBox.Show(error.Message, "StemLab", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
