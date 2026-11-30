// Power Query M: create a Text parameter KPI_Facts_Path with the full CSV path.
// Replace both files together when refreshing a LIVE export. For an archive use its matching pair.
let
    Source = Csv.Document(File.Contents(KPI_Facts_Path), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    BlankToNull = Table.ReplaceValue(Headers,"",null,Replacer.ReplaceValue,{"Valeur"}),
    Typed = Table.TransformColumnTypes(BlankToNull,{{"Societe_ID",type text},{"Exercice_ID",type text},{"Periode_ID",type text},{"Version_ID",type text},{"Fait_ID",type text},{"KPI_Code",type text},{"Debut",type date},{"Fin",type date},{"Revision",Int64.Type},{"Valeur",type number}},"en-US"),
    Checked = if Table.RowCount(Typed) <> Table.RowCount(Table.Distinct(Typed,{"Fait_ID"})) then error "Fait_ID duplique : verifier le grain du fichier." else Typed
in
    Checked
