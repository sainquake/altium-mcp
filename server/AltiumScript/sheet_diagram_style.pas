// Style existing SchDoc objects only. Native sheet captions use the parent UID.
function SDSText(Kind: String): Boolean;
begin
    Result := (Kind = 'text') or (Kind = 'sheet_name') or (Kind = 'sheet_filename');
end;

procedure SDSCollect(Doc: ISch_Document; Objects: TInterfaceList; Kinds, UIDs: TStringList);
var
    Iter, Children: ISch_Iterator;
    Obj: ISch_GraphicalObject;
    Symbol: ISch_SheetSymbol;
    Entry: ISch_SheetEntry;
    Kind: String;
begin
    Iter := Doc.SchIterator_Create;
    Iter.AddFilter_ObjectSet(MkSet(eSheetSymbol, eRectangle, eLabel, ePolyline, ePort, eWire, eNetLabel));
    try
        Obj := Iter.FirstSchObject;
        while Obj <> nil do
        begin
            if (Obj.Container <> nil) and (Obj.Container.ObjectId = 32) then
            begin
                Kind := EditKind(Obj);
                if Obj.ObjectId = eRectangle then Kind := 'rectangle';
                if Obj.ObjectId = ePolyline then Kind := 'polyline';
                if Obj.ObjectId = eSheetSymbol then Kind := 'sheet_symbol';
                Objects.Add(Obj); Kinds.Add(Kind); UIDs.Add(Obj.UniqueId);
                if Kind = 'sheet_symbol' then
                begin
                    Symbol := Obj;
                    Objects.Add(Symbol.SheetName); Kinds.Add('sheet_name'); UIDs.Add(Symbol.UniqueId);
                    Objects.Add(Symbol.SheetFileName); Kinds.Add('sheet_filename'); UIDs.Add(Symbol.UniqueId);
                    Children := Symbol.SchIterator_Create;
                    Children.AddFilter_ObjectSet(MkSet(eSheetEntry));
                    try
                        Entry := Children.FirstSchObject;
                        while Entry <> nil do
                        begin
                            Objects.Add(Entry); Kinds.Add('sheet_entry'); UIDs.Add(Entry.UniqueId);
                            Entry := Children.NextSchObject;
                        end;
                    finally Symbol.SchIterator_Destroy(Children); end;
                end;
            end;
            Obj := Iter.NextSchObject;
        end;
    finally Doc.SchIterator_Destroy(Iter); end;
end;

function SDSFontID(Obj: ISch_GraphicalObject; Kind: String): Integer;
begin
    if Kind = 'sheet_entry' then Result := Obj.TextFontId
    else Result := Obj.FontId;
end;

function SDSStyle(Obj: ISch_GraphicalObject; Kind: String): TStringList;
var
    S: TStringList;
    F: Integer;
begin
    S := TStringList.Create;
    try
        S.Values['color'] := IntToStr(Obj.Color);
        if (Kind = 'sheet_symbol') or (Kind = 'rectangle') then
        begin
            S.Values['is_solid'] := UPBool(Obj.IsSolid);
            S.Values['area_color'] := IntToStr(Obj.AreaColor);
        end;
        if (Kind = 'sheet_symbol') or (Kind = 'rectangle') or (Kind = 'polyline') or (Kind = 'wire') then
            S.Values['line_width'] := IntToStr(Obj.LineWidth);
        if (Kind = 'sheet_entry') or (Kind = 'port') then
        begin
            S.Values['area_color'] := IntToStr(Obj.AreaColor);
            S.Values['text_color'] := IntToStr(Obj.TextColor);
        end;
        if SDSText(Kind) then
        begin
            S.Values['x'] := UPCoord(Obj.Location.X);
            S.Values['y'] := UPCoord(Obj.Location.Y);
            if Kind <> 'text' then S.Values['is_hidden'] := UPBool(Obj.IsHidden);
        end;
        if SDSText(Kind) or (Kind = 'net_label') then
        begin
            S.Values['justification'] := IntToStr(Obj.Justification);
            S.Values['orientation'] := IntToStr(Obj.Orientation);
        end;
        if SDSText(Kind) or (Kind = 'net_label') or (Kind = 'sheet_entry') or (Kind = 'port') then
        begin
            F := SDSFontID(Obj, Kind);
            S.Values['font_name'] := SchServer.FontManager.FontName[F];
            S.Values['font_size'] := IntToStr(SchServer.FontManager.Size[F]);
            S.Values['font_bold'] := UPBool(SchServer.FontManager.Bold[F]);
            S.Values['font_italic'] := UPBool(SchServer.FontManager.Italic[F]);
            S.Values['font_underline'] := UPBool(SchServer.FontManager.UnderLine[F]);
            S.Values['font_strikeout'] := UPBool(SchServer.FontManager.StrikeOut[F]);
        end;
        Result := S;
    except
        S.Free;
        raise;
    end;
end;

function SDSRow(Obj: ISch_GraphicalObject; Kind, UID: String; S: TStringList): String;
var
    P, Points: TStringList;
    Rect: ISch_Rectangle;
    J: Integer;
begin
    P := TStringList.Create;
    try
        AddJSONProperty(P, 'type', Kind);
        if (Kind = 'sheet_name') or (Kind = 'sheet_filename') then
        begin
            AddJSONProperty(P, 'unique_id', UID);
            AddJSONProperty(P, 'caption_uid', Obj.UniqueId);
        end
        else AddJSONProperty(P, 'unique_id', Obj.UniqueId);
        if not SDSText(Kind) then
        begin
            AddJSONProperty(P, 'x', UPCoord(Obj.Location.X), False);
            if Kind = 'sheet_symbol' then AddJSONProperty(P, 'y', UPCoord(Obj.Location.Y - Obj.YSize), False)
            else AddJSONProperty(P, 'y', UPCoord(Obj.Location.Y), False);
        end;
        if SDSText(Kind) or (Kind = 'net_label') then AddJSONProperty(P, 'text', Obj.Text);
        if Kind = 'sheet_symbol' then
        begin
            AddJSONProperty(P, 'designator', Obj.SheetName.Text);
            AddJSONProperty(P, 'filename', Obj.SheetFileName.Text);
            AddJSONProperty(P, 'width', UPCoord(Obj.XSize), False);
            AddJSONProperty(P, 'height', UPCoord(Obj.YSize), False);
        end;
        if Kind = 'rectangle' then
        begin
            Rect := Obj;
            AddJSONProperty(P, 'width', UPCoord(Rect.Corner.X - Rect.Location.X), False);
            AddJSONProperty(P, 'height', UPCoord(Rect.Corner.Y - Rect.Location.Y), False);
        end;
        if (Kind = 'port') or (Kind = 'sheet_entry') then
        begin
            AddJSONProperty(P, 'name', Obj.Name);
            AddJSONInteger(P, 'io_type', Obj.IOType);
            if Kind = 'sheet_entry' then
            begin
                AddJSONProperty(P, 'owner_unique_id', Obj.OwnerSheetSymbol.UniqueId);
                AddJSONProperty(P, 'side', DiagramSideName(Obj.Side));
                AddJSONProperty(P, 'offset', UPCoord(Obj.DistanceFromTop), False);
            end
            else AddJSONProperty(P, 'width', UPCoord(Obj.Width), False);
        end;
        if (Kind = 'polyline') or (Kind = 'wire') then
        begin
            Points := TStringList.Create;
            try
                for J := 1 to Obj.VerticesCount do
                    Points.Add('[' + UPCoord(Obj.Vertex[J].X) + ',' + UPCoord(Obj.Vertex[J].Y) + ']');
                P.Add('"points":' + BuildJSONArray(Points));
            finally Points.Free; end;
        end;
        P.Add('"style":' + UPStateJSON(S));
        Result := BuildJSONObject(P);
    finally P.Free; end;
end;

procedure SDSApply(Obj: ISch_GraphicalObject; Kind: String; Spec: TStringList; P: String);
var
    S: TStringList;
    F, I: Integer;
    Key: String;
    ChangeFont: Boolean;
begin
    S := SDSStyle(Obj, Kind);
    try
        ChangeFont := False;
        for I := 0 to S.Count - 1 do
        begin
            Key := S.Names[I];
            if (Pos('font_', Key) = 1) and EditHas(Spec, P + Key) then
            begin
                S.Values[Key] := EditValue(Spec, P + Key);
                ChangeFont := True;
            end;
        end;
        if ChangeFont then
        begin
            F := SDSFontID(Obj, Kind);
            F := SchServer.FontManager.GetFontID(StrToInt(S.Values['font_size']), SchServer.FontManager.Rotation[F],
                S.Values['font_underline'] = '1', S.Values['font_italic'] = '1',
                S.Values['font_bold'] = '1', S.Values['font_strikeout'] = '1', S.Values['font_name']);
            if Kind = 'sheet_entry' then Obj.TextFontId := F else Obj.FontId := F;
        end;
        if EditHas(Spec, P+'color') then Obj.Color := StrToInt(Spec.Values[P+'color']);
        if EditHas(Spec, P+'text_color') then Obj.TextColor := StrToInt(Spec.Values[P+'text_color']);
        if EditHas(Spec, P+'area_color') then Obj.AreaColor := StrToInt(Spec.Values[P+'area_color']);
        if EditHas(Spec, P+'is_solid') then Obj.IsSolid := Spec.Values[P+'is_solid'] = '1';
        if EditHas(Spec, P+'line_width') then Obj.LineWidth := StrToInt(Spec.Values[P+'line_width']);
        if EditHas(Spec, P+'orientation') then Obj.Orientation := StrToInt(Spec.Values[P+'orientation']);
        if EditHas(Spec, P+'justification') then Obj.Justification := StrToInt(Spec.Values[P+'justification']);
        if EditHas(Spec, P+'is_hidden') then Obj.IsHidden := Spec.Values[P+'is_hidden'] = '1';
        if SDSText(Kind) and EditHas(Spec, P+'x') then
            Obj.Location := Point(MilsToCoord(SafeStrToFloat(Spec.Values[P+'x'])),
                                  MilsToCoord(SafeStrToFloat(Spec.Values[P+'y'])));
    finally S.Free; end;
end;

function ExecuteSheetDiagramStyle(Request: TStringList): String;
var
    Spec, Props, Kinds, UIDs, Targets, Changes, BeforeRows, Rows, S: TStringList;
    Objects: TInterfaceList;
    Doc: ISch_Document;
    ClientDoc: IServerDocument;
    Obj: ISch_GraphicalObject;
    Path, SpecPath, ErrorText, P, Kind, UID: String;
    I, J, Index, Count, Matches, Updated, Failed: Integer;
    WasModified, Started: Boolean;
begin
    Spec := TStringList.Create;
    Props := TStringList.Create;
    Kinds := TStringList.Create;
    UIDs := TStringList.Create;
    Targets := TStringList.Create;
    Changes := TStringList.Create;
    BeforeRows := TStringList.Create;
    Rows := TStringList.Create;
    Objects := TInterfaceList.Create;
    Doc := nil; ClientDoc := nil;
    ErrorText := ''; Path := ''; SpecPath := '';
    WasModified := False; Started := False; Updated := 0; Failed := -1;
    try
        try
            repeat
                for I := 0 to Request.Count - 1 do
                    if Pos('"spec_file"', Request[I]) > 0 then SpecPath := JSONLineValue(Request[I]);
                if not FileExists(SpecPath) then begin ErrorText := 'Style spec file not found'; Break; end;
                Spec.LoadFromFile(SpecPath);
                Path := EditValue(Spec, 'sheet_path');
                Count := StrToIntDef(Spec.Values['count'], -1);
                if (Count < 0) or (Count > 1000) or not SameText(ExtractFileExt(Path), '.SchDoc') then
                begin ErrorText := 'Invalid target path or count'; Break; end;
                Doc := CloneOpenSheet(Path, ClientDoc);
                if Doc = nil then begin ErrorText := 'Exact target SchDoc could not be opened'; Break; end;
                WasModified := ClientDoc.Modified;
                SDSCollect(Doc, Objects, Kinds, UIDs);
                // Keep native object references through preflight and readback. Never reselect by position.
                if Count = 0 then
                    for I := 0 to Objects.Count - 1 do Targets.Add(IntToStr(I));
                for I := 0 to Count - 1 do
                begin
                    ReportProgress;
                    Failed := I;
                    P := IntToStr(I) + '.';
                    UID := EditValue(Spec, P+'unique_id');
                    Kind := Spec.Values[P+'type'];
                    Matches := 0;
                    Index := -1;
                    for J := 0 to Objects.Count - 1 do
                        if (Kinds[J] = Kind) and (UIDs[J] = UID) then
                        begin Index := J; Matches := Matches + 1; end;
                    if (UID = '') or (Matches <> 1) or (Targets.IndexOf(IntToStr(Index)) >= 0) then
                    begin ErrorText := 'Each type and UID must match one distinct object: ' + Kind + ' ' + UID; Break; end;
                    Targets.Add(IntToStr(Index));
                    Obj := Objects.Items[Index];
                    S := SDSStyle(Obj, Kind);
                    try
                        BeforeRows.Add(SDSRow(Obj, Kind, UID, S));
                        if Kind = 'port' then
                            for J := 0 to S.Count - 1 do
                                if (Pos('font_', S.Names[J]) = 1) and EditHas(Spec, P+'set.'+S.Names[J]) then
                                    ErrorText := 'Port fonts are read-only to preserve endpoints';
                        if ErrorText <> '' then Break;
                        if not UPMatches(S, Spec, P+'set.') then Changes.Add(IntToStr(I));
                    finally S.Free; end;
                end;
                if ErrorText <> '' then Break;
                if Changes.Count > 0 then
                begin
                    SchServer.ProcessControl.PreProcess(Doc, '');
                    try
                        for J := 0 to Changes.Count - 1 do
                        begin
                            ReportProgress;
                            Failed := StrToInt(Changes[J]);
                            Index := StrToInt(Targets[Failed]);
                            Obj := Objects.Items[Index];
                            Started := True;
                            SchServer.RobotManager.SendMessage(Obj.I_ObjectAddress, c_BroadCast, SCHM_BeginModify, 0);
                            try SDSApply(Obj, Kinds[Index], Spec, Changes[J]+'.set.');
                            finally SchServer.RobotManager.SendMessage(Obj.I_ObjectAddress, c_BroadCast, SCHM_EndModify, 0); end;
                            Updated := Updated + 1;
                        end;
                    finally
                        SchServer.ProcessControl.PostProcess(Doc, '');
                        if Started then begin ClientDoc.SetModified(True); Doc.GraphicallyInvalidate; end;
                    end;
                end;
                for I := 0 to Targets.Count - 1 do
                begin
                    Failed := I;
                    if (I mod 25) = 0 then ReportProgress;
                    Index := StrToInt(Targets[I]);
                    Obj := Objects.Items[Index];
                    S := SDSStyle(Obj, Kinds[Index]);
                    try Rows.Add(SDSRow(Obj, Kinds[Index], UIDs[Index], S));
                    finally S.Free; end;
                end;
            until True;
        except ErrorText := 'Sheet diagram style API failure: ' + ExceptionMessage; end;
        AddJSONBoolean(Props, 'success', ErrorText = '');
        AddJSONProperty(Props, 'sheet_path', Path);
        AddJSONProperty(Props, 'coordinate_units', 'mils');
        AddJSONBoolean(Props, 'saved', False);
        AddJSONBoolean(Props, 'was_modified', WasModified);
        if ClientDoc <> nil then AddJSONBoolean(Props, 'is_modified', ClientDoc.Modified);
        AddJSONInteger(Props, 'updated_count', Updated);
        AddJSONBoolean(Props, 'may_have_partial_changes', Started and (ErrorText <> ''));
        if ErrorText <> '' then
        begin
            AddJSONProperty(Props, 'error', ErrorText);
            AddJSONInteger(Props, 'failed_index', Failed);
        end;
        Props.Add('"before":' + BuildJSONArray(BeforeRows));
        Props.Add('"objects":' + BuildJSONArray(Rows));
        Result := BuildJSONObject(Props);
    finally
        Objects.Free; Spec.Free; Props.Free; Kinds.Free; UIDs.Free;
        Targets.Free; Changes.Free; BeforeRows.Free; Rows.Free;
    end;
end;
