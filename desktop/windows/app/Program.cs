using System;
using System.IO;
using System.Windows.Forms;

namespace Diavifin.Desktop;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        bool checkOnly = args.Length == 1 && args[0] == "--check-config";
        if (args.Length != 0 && !checkOnly) return 64;

        OriginPolicy policy;
        try
        {
            policy = OriginPolicy.Load(Path.Combine(AppContext.BaseDirectory, OriginPolicy.ConfigName));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or FormatException)
        {
            if (!checkOnly)
                MessageBox.Show("Demandez au service IT de configurer server-origin.txt dans le dossier d'installation. Une origine HTTPS valide est obligatoire.",
                    "DIAVIFIN - configuration requise", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 2;
        }
        if (checkOnly) return 0; // No connection, browser initialization or certificate trust changes.

        ApplicationConfiguration.Initialize();
        Application.Run(new MainForm(policy));
        return 0;
    }
}
