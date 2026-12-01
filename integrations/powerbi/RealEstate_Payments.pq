// Parameter RealEstate_Payments_Path: absolute path to the payments CSV from RC19.
// Keep cheque_number, sale_id, payment_id and notary_reference as text.
let
    Source = Csv.Document(File.Contents(RealEstate_Payments_Path), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    Nulls = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, Table.ColumnNames(Headers)),
    Typed = Table.TransformColumnTypes(Nulls, {{"revision", Int64.Type}, {"as_of", type date}, {"currency", type text}, {"digest", type text}, {"id", type text}, {"sale_id", type text}, {"payment_id", type text}, {"cheque_number", type text}, {"notary_reference", type text}, {"expected", Currency.Type}, {"expected_on", type date}, {"declared_received", Currency.Type}, {"verified_received", Currency.Type}, {"received_on", type date}, {"notary_received", Currency.Type}, {"notary_remitted", Currency.Type}, {"notary_balance", Currency.Type}}, "en-US")
in
    Typed
