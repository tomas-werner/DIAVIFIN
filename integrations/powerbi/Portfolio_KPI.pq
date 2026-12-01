// Power Query M: define the text parameter Portfolio_KPI_Path first.
// Replace the complete file on refresh; never append snapshots of the portfolio.
let
    Source = Csv.Document(File.Contents(Portfolio_KPI_Path), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),
    EmptyToNull = Table.ReplaceValue(Headers,"",null,Replacer.ReplaceValue,{"value","candidate_comparison_key"}),
    Types = Table.TransformColumnTypes(EmptyToNull,{{"dataset_digest",type text},{"workspace_id",type text},{"company_id",type text},{"report_id",type text},{"snapshot_id",type text},{"fact_id",type text},{"kpi_code",type text},{"currency",type text},{"unit",type text},{"period_start",type date},{"period_end",type date},{"report_revision",Int64.Type},{"workspace_revision",Int64.Type},{"source_count",Int64.Type},{"value",type number},{"report_partial",type logical},{"has_reserves",type logical}},"en-US"),
    SingleExport = if List.Count(List.Distinct(Types[dataset_digest])) <> 1 then error "Utiliser un seul export portefeuille complet" else Types,
    UniqueFacts = if Table.RowCount(SingleExport) <> Table.RowCount(Table.Distinct(SingleExport,{"fact_id"})) then error "Fait duplique" else SingleExport,
    ValidValues = if Table.RowCount(Table.SelectRows(UniqueFacts, each ([state] = "ok" and [value] = null) or ([state] <> "ok" and [value] <> null))) > 0 then error "Etat de valeur incoherent" else UniqueFacts
in
    ValidValues
