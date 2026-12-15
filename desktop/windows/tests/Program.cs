using Diavifin.Desktop;

int checks = 0;
void Check(bool condition, string description)
{
    if (!condition) throw new Exception("FAIL: " + description);
    checks++;
}
var policy = OriginPolicy.Parse("https://portal.example:8443/");
foreach (var value in new[] {
    "https://portal.example:8443", "https://PORTAL.EXAMPLE:8443/home",
    "https://portal.example:8443/api/export?period=2026#results" })
    Check(policy.AllowsNavigation(value), "same origin " + value);

foreach (var value in new[] {
    "", "http://portal.example:8443", "https://portal.example", "https://portal.example:443/",
    "https://portal.example.evil:8443", "https://portal.example.:8443",
    "https://portal.example:8443@evil.example/", "https://@portal.example:8443/",
    "https://a:b@portal.example:8443/", "https://portal.example:8443\\@evil.example/",
    "https://portal.example:8443/\n", "https://portal.example:8443/ x",
    "https://%70ortal.example:8443/", "file:///C:/test.html",
    "javascript:alert(1)", "data:text/html,hi", "about:blank",
    "blob:https://portal.example:8443/id", "//portal.example:8443", "mailto:test@example.invalid" })
    Check(!policy.AllowsNavigation(value), "blocked navigation " + value);

foreach (var value in new[] {
    "", "http://portal.example", "https://portal.example/path", "https://portal.example/a/..",
    "https://portal.example/./", "https://portal.example//", "https://portal.example?",
    "https://portal.example/#", "https://@portal.example", "https://x:y@portal.example",
    "https://portal.example/\t", " https://portal.example", "https://portal.example\\",
    "file:///C:/index.html", "https://%70ortal.example/" })
{
    bool rejected = false;
    try { OriginPolicy.Parse(value); } catch (FormatException) { rejected = true; }
    Check(rejected, "blocked configuration " + value);
}
Check(OriginPolicy.Parse("https://portal.example").AllowsNavigation("https://portal.example:443/a"), "default HTTPS port");
Check(OriginPolicy.Parse("https://localhost:8443").AllowsNavigation("https://localhost:8443/"), "loopback TLS recipe");
Check(policy.AllowsFrame("about:blank"), "inherited empty frame");
Check(policy.AllowsDownload("blob:https://portal.example:8443/id"), "same-origin blob download");
Check(policy.AllowsFrame("blob:https://portal.example:8443/id"), "same-origin blob frame");
Check(!policy.AllowsDownload("blob:https://evil.example:8443/id"), "external blob download");
Check(!policy.AllowsDownload("blob:null/id"), "opaque blob blocked");
Check(!policy.AllowsFrame("https://evil.example/"), "external frame blocked");
Check(!policy.AllowsDownload("file:///C:/test.pdf"), "local file download blocked");
var temp = Path.GetTempFileName();
try
{
    File.WriteAllText(temp, "https://portal.example:8443/\r\n");
    Check(OriginPolicy.Load(temp).AllowsNavigation("https://portal.example:8443/"), "administrator file");
    File.WriteAllText(temp, new string('x', 2049));
    bool rejected = false;
    try { OriginPolicy.Load(temp); } catch (FormatException) { rejected = true; }
    Check(rejected, "oversized configuration");
}
finally { File.Delete(temp); }

Console.WriteLine($"PASS desktop origin policy: {checks} checks; no network or production data.");
