// Power Query M: create a Text parameter KPI_Sources_Path with the full CSV path.
// Relationship: KPI_Facts[Fait_ID] (1) -> KPI_Sources[fact_id] (*), single direction.
let
    Source = Csv.Document(File.Contents(KPI_Sources_Path), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    Typed = Table.TransformColumnTypes(Headers,{{"fact_id",type text},{"id",type text},{"snapshot",type text},{"period",type text},{"code",type text},{"amount",type text},{"unit",type text},{"version",type text}},"en-US")
in
    Typed
