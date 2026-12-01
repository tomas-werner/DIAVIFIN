// Parameter RealEstate_Advances_Path: absolute path to the sales CSV from RC19.
// One row per sale, current saved records at selected date; not historic stock.
let
    Source = Csv.Document(File.Contents(RealEstate_Advances_Path), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    Nulls = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, Table.ColumnNames(Headers)),
    Typed = Table.TransformColumnTypes(Nulls, {{"revision", Int64.Type}, {"as_of", type date}, {"currency", type text}, {"digest", type text}, {"id", type text}, {"program_id", type text}, {"unit_id", type text}, {"unit_code", type text}, {"land_title", type text}, {"buyer", type text}, {"price", Currency.Type}, {"advance_expected", Currency.Type}, {"advance_received", Currency.Type}, {"advance_remaining", Currency.Type}, {"advance_due", type date}, {"company_received", Currency.Type}, {"daam_received", Currency.Type}, {"notary_balance", Currency.Type}, {"payment_count", Int64.Type}, {"advance_status", type text}}, "en-US")
in
    Typed
