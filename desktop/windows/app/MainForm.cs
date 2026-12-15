using System;
using System.Collections;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Diavifin.Desktop;

internal sealed class MainForm : Form
{
    private readonly OriginPolicy policy;
    private readonly WebView2 web = new() { Dock = DockStyle.Fill };
    private readonly ToolStripLabel status = new("Initialisation...");
    private readonly ToolStripButton back = new("Retour");
    private readonly ToolStripButton reload = new("Actualiser");
    private readonly ToolStripButton home = new("Accueil");
    private readonly ToolStripButton browser = new("Ouvrir dans le navigateur");

    internal MainForm(OriginPolicy policy)
    {
        this.policy = policy;
        Text = "DIAVIFIN | " + policy.Origin.Authority;
        MinimumSize = new Size(800, 600);
        Size = new Size(1280, 850);
        StartPosition = FormStartPosition.CenterScreen;
        var bar = new ToolStrip { Dock = DockStyle.Top, GripStyle = ToolStripGripStyle.Hidden };
        bar.Items.AddRange(new ToolStripItem[] { home, back, reload, browser, new ToolStripSeparator(), status });
        Controls.Add(web);
        Controls.Add(bar);
        bar.BringToFront();
        back.Enabled = reload.Enabled = home.Enabled = false;
        home.Click += (_, _) => web.CoreWebView2?.Navigate(policy.Origin.AbsoluteUri);
        back.Click += (_, _) => { if (web.CoreWebView2?.CanGoBack == true) web.CoreWebView2.GoBack(); };
        reload.Click += (_, _) => web.CoreWebView2?.Reload();
        // User action only; do not pass a URL taken from web content to the OS.
        browser.Click += (_, _) =>
        {
            try { Process.Start(new ProcessStartInfo(policy.Origin.AbsoluteUri) { UseShellExecute = true }); }
            catch { status.Text = "Navigateur indisponible."; }
        };
        Shown += async (_, _) => await InitializeWebAsync();
    }

    private async Task InitializeWebAsync()
    {
        try
        {
            // Do not honor process-level runtime/debugging/certificate overrides.
            foreach (DictionaryEntry item in Environment.GetEnvironmentVariables())
                if (item.Key is string key && key.StartsWith("WEBVIEW2_", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("WebView2 environment overrides are not allowed.");

            var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (string.IsNullOrEmpty(local)) throw new IOException("Windows profile unavailable.");
            var id = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(policy.Origin.AbsoluteUri)));
            var profile = Path.Combine(local, "DIAVIFIN", "WebView2", id);
            var environment = await CoreWebView2Environment.CreateAsync(userDataFolder: profile);
            if (IsDisposed) return;
            var options = environment.CreateCoreWebView2ControllerOptions();
            options.IsInPrivateModeEnabled = true;
            await web.EnsureCoreWebView2Async(environment, options);
            if (IsDisposed) return;
            var core = web.CoreWebView2;
            if (core is null) throw new InvalidOperationException("WebView2 unavailable.");
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsWebMessageEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;

            core.NavigationStarting += (_, e) =>
            {
                if (!policy.AllowsNavigation(e.Uri)) { e.Cancel = true; status.Text = "Navigation externe bloquee."; }
            };
            core.FrameNavigationStarting += (_, e) => { if (!policy.AllowsFrame(e.Uri)) e.Cancel = true; };
            core.NewWindowRequested += (_, e) =>
            {
                e.Handled = true;
                // No popup or external protocol; same-origin links stay inside the client.
                if (policy.AllowsNavigation(e.Uri)) core.Navigate(e.Uri);
                else status.Text = "Fenetre bloquee. Utilisez le navigateur si necessaire.";
            };
            core.PermissionRequested += (_, e) =>
            {
                e.State = CoreWebView2PermissionState.Deny;
                e.SavesInProfile = false;
            };
            core.ServerCertificateErrorDetected += (_, e) =>
            {
                e.Action = CoreWebView2ServerCertificateErrorAction.Cancel;
                status.Text = "Certificat HTTPS non valide.";
            };
            core.LaunchingExternalUriScheme += (_, e) => e.Cancel = true;
            core.DownloadStarting += (_, e) =>
            {
                if (!policy.AllowsDownload(e.DownloadOperation.Uri))
                {
                    e.Cancel = true;
                    e.Handled = true;
                    status.Text = "Telechargement externe bloque.";
                }
                // Otherwise leave the standard browser download UI in control.
            };
            core.HistoryChanged += (_, _) => back.Enabled = core.CanGoBack;
            core.NavigationCompleted += (_, e) =>
            {
                status.Text = e.IsSuccess ? "Serveur : " + policy.Origin.Authority :
                    "Connexion indisponible (" + e.WebErrorStatus + ").";
            };
            reload.Enabled = home.Enabled = true;
            core.Navigate(policy.Origin.AbsoluteUri);
        }
        catch (Exception)
        {
            if (IsDisposed) return;
            status.Text = "Initialisation impossible.";
            MessageBox.Show("Verifiez le runtime Microsoft Edge WebView2 Evergreen, le profil Windows et la configuration IT. Aucun contournement HTTPS n'est autorise.",
                "DIAVIFIN - demarrage", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            web.Dispose();
        }
    }
}
