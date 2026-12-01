// RC32.4F - un ZIP extrait dans un dossier dedie, parametre texte Cockpit_Folder.
// Modele M a valider dans Power BI Desktop, pas de connexion directe.
// Les montants restent en texte decimal pour ne perdre aucune precision ; blancs = null.
let
    Folder = if Text.EndsWith(Cockpit_Folder,"/") or Text.EndsWith(Cockpit_Folder,"\") then Cockpit_Folder else Cockpit_Folder & "/",
    Manifest = Json.Document(File.Contents(Folder & "manifest.json")),
    Digest = if Manifest[engine] <> "diavifin.direction-cockpit.rc324f.v1" then error "Version cockpit incompatible" else Manifest[digest],
    ReadTable = (Name as text, Nullable as list, Types as list) as table =>
        let
            Csv = Csv.Document(File.Contents(Folder & Name & ".csv"), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
            Headers = Table.PromoteHeaders(Csv,[PromoteAllScalars=true]),
            Expected = {"dataset_digest"} & Record.Field(Manifest[schema],Name),
            Checked = if Table.ColumnNames(Headers) <> Expected then error "Colonnes incompatibles" else if Table.RowCount(Headers) <> Record.Field(Manifest[counts],Name) then error "Nombre de lignes incompatible" else if not List.AllTrue(List.Transform(Headers[dataset_digest], each _ = Digest)) then error "Extractions melangees" else Headers,
            Nulls = if List.IsEmpty(Nullable) then Checked else Table.ReplaceValue(Checked,"",null,Replacer.ReplaceValue,Nullable),
            Result = Table.TransformColumnTypes(Nulls,Types,"en-US")
        in Result,
    Sources = ReadTable("Sources",{"scenario_id","budget_digest","budget_comparable","budget_only","actual_only","budget_exclusions","budget_approved_entries","budget_actual_lines","calendar_digest","calendar_tasks","calendar_issues"},{{"source_id",type text},{"revision",Int64.Type},{"period_start",type date},{"period_end",type date},{"source_approved",type logical},{"budget_comparable",Int64.Type},{"budget_only",Int64.Type},{"actual_only",Int64.Type},{"budget_approved_entries",Int64.Type},{"budget_actual_lines",Int64.Type},{"calendar_tasks",Int64.Type},{"calendar_issues",Int64.Type}}),
    Indicateurs = ReadTable("Indicateurs",{"value_4dp","denominator","reason"},{{"source_id",type text},{"value_4dp",type text},{"numerator",type text},{"denominator",type text},{"multiplier",Int64.Type}}),
    Budget = ReadTable("Budget",{"budget","actual","delta","delta_pct","assessment","budget_id"},{{"source_id",type text},{"budget",type text},{"actual",type text},{"delta",type text},{"delta_pct",type text}}),
    Echeances = ReadTable("Echeances",{"due_date","event_date","remaining_as_of","responsible_id"},{{"source_id",type text},{"due_date",type date},{"event_date",type date},{"remaining_as_of",type text}}),
    Alertes = ReadTable("Alertes",{"reference"},{{"source_id",type text}}),
    Unique = (T as table,K as list) as logical => Table.RowCount(T)=Table.RowCount(Table.Distinct(T,K)),
    Valid = Unique(Sources,{"source_id"}) and Unique(Indicateurs,{"source_id","code"}) and Unique(Budget,{"source_id","account_id","project_id","cost_center_id"}) and Unique(Echeances,{"source_id","task_id"}),
    FK = (Child as table) as logical => Table.RowCount(Table.NestedJoin(Child,{"source_id"},Sources,{"source_id"},"_parent",JoinKind.LeftAnti)) = 0,
    Relations = FK(Indicateurs) and FK(Budget) and FK(Echeances) and FK(Alertes),
    Result = if not Valid or not Relations then error "Cles ou relations incoherentes" else [Sources=Sources,Indicateurs=Indicateurs,Budget=Budget,Echeances=Echeances,Alertes=Alertes]
in
    Result
