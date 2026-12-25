using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

// Keep interpreter selection and the frontend build in StemLab.cmd.
internal static class Launcher
{
    [STAThread]
    static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string log = Path.Combine(root, "Cache", "launcher.log");
        bool buildOnly = args.Length == 1 && args[0] == "--build-only";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(log));
            var start = new ProcessStartInfo
            {
                FileName = Path.Combine(Environment.SystemDirectory, "cmd.exe"),
                WorkingDirectory = root,
                Arguments = "/d /c StemLab.cmd " + (buildOnly ? "--build-only " : "") + "> Cache\\launcher.log 2>&1",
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
            if (!buildOnly)
                MessageBox.Show(error.Message, "StemLab", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
