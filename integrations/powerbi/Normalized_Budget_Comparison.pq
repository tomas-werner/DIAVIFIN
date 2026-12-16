// DRAFT: native Power BI Desktop execution still required.
// First verify the complete ZIP using verify_budget_bi.py, then extract the
// three CSVs together into a protected folder. Parameters: Budget_Comparison_Folder
// and Expected_Budget_Fingerprint (text, from the approved synthetic report).
// All values remain exact text. Blank optional values become null.
let
    Folder = if Text.EndsWith(Budget_Comparison_Folder, "/") or Text.EndsWith(Budget_Comparison_Folder, "\") then Budget_Comparison_Folder else Budget_Comparison_Folder & "/",
    Load = (Name as text, Columns as list) as table =>
        let
            Raw = Csv.Document(File.Contents(Folder & Name & ".csv"), [Delimiter=";", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),
            Headers = Table.PromoteHeaders(Raw, [PromoteAllScalars=true]),
            Checked = if Table.ColumnNames(Headers) <> Columns then error "Colonnes inattendues" else Headers,
            Typed = Table.TransformColumnTypes(Checked, List.Transform(Columns, each {_, type text}), "en-US")
        in Typed,
    Context = Load("Contexte", {"key","value"}),
    ContextRecord = Record.FromList(Context[value], Context[key]),
    ContextOK = ContextRecord[format] = "diavifin.normalized_budget_comparison.recipe.v1"
        and ContextRecord[scope] = "synthetic_recipe_only" and ContextRecord[currency] = "MAD"
        and ContextRecord[signed_convention] = "debit_minus_credit"
        and ContextRecord[fingerprint] = Expected_Budget_Fingerprint
        and ContextRecord[production_authorized] = "false"
        and ContextRecord[actual_completeness_confirmed] = "false"
        and ContextRecord[source_workflow_certified] = "false",
    Detail = Load("Comparaison", {"comparison_row_id","account_code","account_name","project_code","cost_center_code","budget_line_id","state","assessment","budget","actual","actual_debit","actual_credit","delta","delta_pct"}),
    Nulls = Table.ReplaceValue(Detail,"",null,Replacer.ReplaceValue,{"project_code","cost_center_code","budget_line_id","assessment","budget","actual","actual_debit","actual_credit","delta","delta_pct"}),
    Links = Load("Justificatifs", {"comparison_row_id","actual_line_id"}),
    IDs = Nulls[comparison_row_id],
    LinkIDs = Links[actual_line_id],
    CountsOK = List.AllTrue(List.Transform({"comparable","budget_only","actual_only"}, (s) => Table.RowCount(Table.SelectRows(Nulls, each [state]=s)) = Number.FromText(Record.Field(ContextRecord,"count_" & s),"en-US")))
        and Table.RowCount(Nulls) = List.Sum(List.Transform({"comparable","budget_only","actual_only"}, each Number.FromText(Record.Field(ContextRecord,"count_" & _),"en-US"))),
    Checked = if not ContextOK or not CountsOK
        or List.Count(List.Distinct(IDs)) <> List.Count(IDs)
        or List.Count(List.Distinct(LinkIDs)) <> List.Count(LinkIDs)
        or not List.IsEmpty(List.Difference(Links[comparison_row_id],IDs))
        then error "Extraction incoherente" else [Contexte=Context,Comparaison=Nulls,Justificatifs=Links]
in
    Checked
