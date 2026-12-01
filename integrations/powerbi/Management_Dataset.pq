// RC29.4. Create a text parameter Management_Folder containing the extracted ZIP folder.
// This query returns a record of six tables. Create reference queries such as = Management_Dataset[Sources].
// Import each extraction together. Do not append extracts, or aggregate ratios/derived statement lines.
let
    Folder = if Text.EndsWith(Management_Folder,"/") or Text.EndsWith(Management_Folder,"\") then Management_Folder else Management_Folder & "/",
    Manifest = Json.Document(File.Contents(Folder & "manifest.json")),
    Digest = if Manifest[version] <> "diavifin.management-reporting.v1" then error "Version de schema incompatible" else Manifest[digest],
    ReadTable = (Name as text, Nullable as list, Types as list) as table =>
        let
            Csv = Csv.Document(File.Contents(Folder & Name & ".csv"), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
            Headers = Table.PromoteHeaders(Csv,[PromoteAllScalars=true]),
            Expected = {"dataset_digest"} & Record.Field(Manifest[schema],Name),
            Checked = if Table.ColumnNames(Headers) <> Expected then error "Colonnes incompatibles" else if Table.RowCount(Headers) <> Record.Field(Manifest[row_counts],Name) then error "Nombre de lignes incompatible" else if not List.AllTrue(List.Transform(Headers[dataset_digest], each _ = Digest)) then error "Empreintes d'extraction differentes" else Headers,
            Nulls = if List.IsEmpty(Nullable) then Checked else Table.ReplaceValue(Checked,"",null,Replacer.ReplaceValue,Nullable),
            Result = Table.TransformColumnTypes(Nulls,Types,"en-US")
        in Result,
    Sources = ReadTable("Sources",{},{{"source_id",type text},{"workspace_revision",Int64.Type},{"period_start",type date},{"period_end",type date},{"fiscal_start",type date},{"fiscal_end",type date},{"source_approved",type logical}}),
    Indicateurs = ReadTable("Indicateurs",{"value","value_exact","comparison_key","reason","formula"},{{"source_id",type text},{"fact_id",type text},{"value",type number},{"value_exact",type text},{"source_count",Int64.Type}}),
    Comptes = ReadTable("Comptes",{"amount"},{{"source_id",type text},{"account_key",type text},{"amount",type number},{"amount_exact",type text}}),
    Tracabilite = ReadTable("Tracabilite",{},{{"source_id",type text},{"fact_id",type text},{"account_key",type text}}),
    Etats = ReadTable("Etats",{"amount"},{{"source_id",type text},{"amount",type number},{"amount_exact",type text}}),
    Alertes = ReadTable("Alertes",{"fact_id"},{{"source_id",type text},{"fact_id",type text}}),
    Unique = (T as table,K as list) as logical => Table.RowCount(T)=Table.RowCount(Table.Distinct(T,K)),
    Valid = Unique(Sources,{"source_id"}) and Unique(Indicateurs,{"fact_id"}) and Unique(Comptes,{"account_key"}) and Unique(Tracabilite,{"fact_id","account_key"}) and Unique(Etats,{"source_id","line_code"}),
    FK = (Child as table,ChildKeys as list,Parent as table,ParentKeys as list) as logical => Table.RowCount(Table.NestedJoin(Child,ChildKeys,Parent,ParentKeys,"_parent",JoinKind.LeftAnti)) = 0,
    Relations = FK(Indicateurs,{"source_id"},Sources,{"source_id"}) and FK(Comptes,{"source_id"},Sources,{"source_id"}) and FK(Etats,{"source_id"},Sources,{"source_id"}) and FK(Alertes,{"source_id"},Sources,{"source_id"}) and FK(Tracabilite,{"source_id","fact_id"},Indicateurs,{"source_id","fact_id"}) and FK(Tracabilite,{"source_id","account_key"},Comptes,{"source_id","account_key"}),
    Result = if not Valid or not Relations then error "Cles ou relations incoherentes" else [Sources=Sources,Indicateurs=Indicateurs,Comptes=Comptes,Tracabilite=Tracabilite,Etats=Etats,Alertes=Alertes]
in
    Result
