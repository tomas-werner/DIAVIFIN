// DIAVIFIN V5 : extract a single ZIP into a private folder.
// Create text parameter Forecast_Export_Folder; returns a record of typed tables.
// Exact decimal values remain text; use explicit conversion only after checking ranges.
// No direct connection to Neon; model not executed in Power BI Desktop.
let
    Folder = if Text.EndsWith(Forecast_Export_Folder,"/") or Text.EndsWith(Forecast_Export_Folder,"\") then Forecast_Export_Folder else Forecast_Export_Folder & "/",
    Manifest = Json.Document(File.Contents(Folder & "manifest.json")),
    Schema = if Manifest[version] <> "diavifin.pilot-planning-export.v1" or not List.Contains({"forecast","forecast_compare","cost_price","cash","cash_history","cash_compare","group_budget","group_budget_adjusted"},Manifest[kind]) or Manifest[production_authorized] <> false then error "Export incompatible" else Manifest[schema],
    Names = Record.FieldNames(Schema),
    ReadTable = (Name as text) as table =>
        let
            Spec = Record.Field(Schema,Name),
            Cols = Record.FieldNames(Spec),
            Raw = Csv.Document(File.Contents(Folder & Name & ".csv"),[Delimiter=";",Encoding=65001,QuoteStyle=QuoteStyle.Csv]),
            Headers = Table.PromoteHeaders(Raw,[PromoteAllScalars=true]),
            Checked = if Table.ColumnNames(Headers) <> ({"dataset_digest"} & Cols) or Table.RowCount(Headers) <> Record.Field(Manifest[row_counts],Name) or not List.AllTrue(List.Transform(Headers[dataset_digest], each _ = Manifest[digest])) then error "Extraction incoherente" else Headers,
            Nulls = Table.ReplaceValue(Checked,"",null,Replacer.ReplaceValue,Cols),
            Types = List.Transform(Cols, each {_, if Record.Field(Spec,_)="integer" then Int64.Type else if Record.Field(Spec,_)="date" then type date else if Record.Field(Spec,_)="boolean" then type logical else type text}),
            Typed = Table.TransformColumnTypes(Nulls,Types,"en-US")
        in
            Typed,
    Tables = Record.FromList(List.Transform(Names,each ReadTable(_)),Names)
in
    Tables
