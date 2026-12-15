using System;
using System.IO;
using System.Linq;

namespace Diavifin.Desktop;

// The native client knows one administrator-provisioned HTTPS origin, never database credentials.
internal sealed class OriginPolicy
{
    internal const string ConfigName = "server-origin.txt";
    internal Uri Origin { get; }

    private OriginPolicy(Uri origin) => Origin = origin;

    private static bool TryHttps(string? raw, out Uri? uri)
    {
        uri = null;
        if (string.IsNullOrEmpty(raw) || raw.Length > 8192 ||
            !raw.StartsWith("https://", StringComparison.OrdinalIgnoreCase) ||
            raw.Any(c => char.IsControl(c) || char.IsWhiteSpace(c)) ||
            raw.Contains('\\') || !Uri.TryCreate(raw, UriKind.Absolute, out var value) ||
            value.Scheme != Uri.UriSchemeHttps || value.UserInfo.Length != 0 ||
            value.HostNameType is not (UriHostNameType.Dns or UriHostNameType.IPv4 or UriHostNameType.IPv6))
            return false;
        // Reject even empty userinfo, including the form https://@host/.
        var authority = raw[8..].Split('/', '?', '#')[0];
        if (authority.Contains('@') || authority.Contains('%') || authority.Length == 0)
            return false;
        uri = value;
        return true;
    }

    internal static OriginPolicy Parse(string raw)
    {
        // Only a literal origin, optionally followed by '/', may be provisioned.
        if (!TryHttps(raw, out var uri) || uri is null ||
            raw.Contains('?') || raw.Contains('#') ||
            (raw[8..].Contains('/') && !raw[8..].EndsWith('/')) ||
            raw[8..].Count(c => c == '/') > 1 || uri.AbsolutePath != "/")
            throw new FormatException("HTTPS origin required (no path, credentials, query or fragment).");
        return new OriginPolicy(new Uri(uri.GetLeftPart(UriPartial.Authority) + "/"));
    }

    internal static OriginPolicy Load(string file)
    {
        using var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (stream.Length is < 1 or > 2048) throw new FormatException("Invalid configuration size.");
        using var reader = new StreamReader(stream);
        return Parse(reader.ReadToEnd().TrimEnd('\r', '\n'));
    }

    internal bool AllowsNavigation(string? raw) =>
        TryHttps(raw, out var uri) && uri is not null &&
        string.Equals(uri.IdnHost, Origin.IdnHost, StringComparison.OrdinalIgnoreCase) &&
        uri.Port == Origin.Port;

    // Blob URLs are allowed only for downloads or frames created by the configured origin.
    private bool AllowsBlob(string? raw) =>
        raw is not null && raw.StartsWith("blob:https://", StringComparison.OrdinalIgnoreCase) &&
        AllowsNavigation(raw[5..]);

    internal bool AllowsFrame(string? raw) =>
        raw == "about:blank" || AllowsNavigation(raw) || AllowsBlob(raw);

    internal bool AllowsDownload(string? raw) => AllowsNavigation(raw) || AllowsBlob(raw);
}
