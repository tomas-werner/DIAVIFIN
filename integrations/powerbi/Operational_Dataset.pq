// RC8: set Operational_Folder to the extracted directory; replace the entire directory at each refresh.
// Returns a record of related tables. Create reference queries = Operational_Dataset[Journal], etc.
// Monetary values remain exact text, with optional numeric companions (fixed decimal, conservative range).
let
    Folder = if Text.EndsWith(Operational_Folder,"/") or Text.EndsWith(Operational_Folder,"\") then Operational_Folder else Operational_Folder & "/",
    Manifest = Json.Document(File.Contents(Folder & "manifest.json")),
    Digest = if Manifest[version] <> "diavifin.operational-bi.v1" then error "Version de schema incompatible" else Manifest[digest],
    Names = {"Sources","Journal","Balance","Factures","Reglements","TVA","Releves","Banque","Immobilisations","Imports","Indicateurs","Etats","Alertes"},
    CheckedNames = if List.Sort(Record.FieldNames(Manifest[schema])) <> List.Sort(Names) then error "Tables incompatibles" else Names,
    ReadTable = (Name as text) as table =>
        let
            Raw = Csv.Document(File.Contents(Folder & Name & ".csv"),[Delimiter=";",Encoding=65001,QuoteStyle=QuoteStyle.Csv]),
            Headers = Table.PromoteHeaders(Raw,[PromoteAllScalars=true]),
            Expected = {"dataset_digest"} & Record.Field(Manifest[schema],Name),
            Checked = if Table.ColumnNames(Headers) <> Expected then error "Colonnes incompatibles" else if Table.RowCount(Headers) <> Record.Field(Manifest[row_counts],Name) then error "Nombre de lignes incompatible" else if not List.AllTrue(List.Transform(Headers[dataset_digest],each _ = Digest)) then error "Extractions melangees" else Headers,
            TextOnly = Table.TransformColumnTypes(Checked,List.Transform(Expected,each {_,type text}),"en-US"),
            Nulls = Table.ReplaceValue(TextOnly,"",null,Replacer.ReplaceValue,Expected),
            Money = Record.FieldOrDefault(Manifest[exact_decimal_columns],Name,{}),
            ToMoney = (v as nullable text) as nullable number =>
                if v=null then null else
                let Signless=Text.TrimStart(v,{"-"}), Parts=Text.Split(Signless,"."), Digits=Text.Combine(Parts), Good=List.Count(Parts)<=2 and Text.Length(Digits)<=15 and Text.Length(Digits)>0 and Text.Select(Digits,{"0".."9"})=Digits and (List.Count(Parts)=1 or Text.Length(Parts{1})<=4)
                in if Good then (try Currency.From(v,"en-US") otherwise null) else null,
            WithMoney = List.Accumulate(Money,Nulls,(T,K)=>Table.AddColumn(T,K & "_number",each ToMoney(Record.Field(_,K)),Currency.Type))
        in WithMoney,
    Tables = Record.FromList(List.Transform(CheckedNames,each ReadTable(_)),CheckedNames),
    Unique = (T as table,K as list) as logical => Table.RowCount(T)=Table.RowCount(Table.Distinct(T,K)) and not List.AnyTrue(List.Transform(Table.ToRows(Table.SelectColumns(T,K)), each List.Contains(_,null))),
    Fk = (Child as table,CK as list,Parent as table,PK as list) as logical => Table.RowCount(Table.NestedJoin(Child,CK,Parent,PK,"_parent",JoinKind.LeftAnti))=0,
    Keys = [Sources={"source_id"},Journal={"line_key"},Balance={"source_id","account_id"},Factures={"invoice_key"},Reglements={"source_id","payment_id"},TVA={"source_id","line_id"},Releves={"statement_key"},Banque={"source_id","transaction_id"},Immobilisations={"source_id","asset_id"},Imports={"source_id","batch_id"},Indicateurs={"source_id","code"},Etats={"source_id","line_code"}],
    ValidKeys = List.AllTrue(List.Transform(Record.FieldNames(Keys),each Unique(Record.Field(Tables,_),Record.Field(Keys,_)))),
    Relations = List.AllTrue(List.Transform(List.RemoveItems(Names,{"Sources"}),each Fk(Record.Field(Tables,_),{"source_id"},Tables[Sources],{"source_id"}))) and Fk(Tables[TVA],{"source_id","invoice_key"},Tables[Factures],{"source_id","invoice_key"}) and Fk(Tables[Banque],{"source_id","statement_key"},Tables[Releves],{"source_id","statement_key"}),
    Result = if not ValidKeys or not Relations then error "Cles ou relations BI incoherentes" else Tables
in
    Result
