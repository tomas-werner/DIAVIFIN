// RC32.1E: local CSV export. Create text parameter Analytic_Budget_Path.
// One report digest per imported file. Missing numeric values remain null.
// Currency.Type uses fixed decimal precision (4 places); out-of-range values error.
let
    Source = Csv.Document(File.Contents(Analytic_Budget_Path), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    Numbers = {"budget", "actual", "actual_debit", "actual_credit", "delta", "delta_pct"},
    Blanks = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, Numbers),
    Typed = Table.TransformColumnTypes(Blanks, {
        {"period_start", type date}, {"period_end", type date}, {"revision", Int64.Type},
        {"scenario_version", Int64.Type}, {"actual_line_count", Int64.Type},
        {"budget", Currency.Type}, {"actual", Currency.Type},
        {"actual_debit", Currency.Type}, {"actual_credit", Currency.Type},
        {"delta", Currency.Type}, {"delta_pct", type number}
    }, "en-US")
in
    Typed
