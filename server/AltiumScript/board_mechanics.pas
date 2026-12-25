// Snapshot first, then compare the same native state immediately before writing.
// Coordinates are integer Altium units relative to the existing board origin.
function BMPoint(X, Y: Integer): String;
begin
    Result := IntToStr(X) + ',' + IntToStr(Y);
end;

function BMState(B: IPCB_Board; LayerNum: Integer; Holes: Boolean): String;
var
    It: IPCB_BoardIterator;
    Obj: IPCB_Primitive;
    Pad: IPCB_Pad;
    Reg: IPCB_Region;
    S: TPolySegment;
    P, Edges, Outline, Regions, Points, Pads, Obstacles, Nets: TStringList;
    OX, OY, I, LayerID: Integer;
    R: TCoordRect;
    M, Cache: IDispatch;
    LabelText, NetName: String;
begin
    OX := B.XOrigin; OY := B.YOrigin;
    M := B.LayerStack_V7.LayerObject_V7[ILayer.MechanicalLayer(LayerNum)];
    if M = nil then begin Result := ''; Exit; end;
    LayerID := PCBLayerFromName('Mechanical ' + IntToStr(LayerNum));
    P := TStringList.Create; Edges := TStringList.Create; Outline := TStringList.Create;
    Regions := TStringList.Create; Points := TStringList.Create; Pads := TStringList.Create;
    Nets := TStringList.Create; Obstacles := TStringList.Create;
    try
        P.Add('"origin":[' + BMPoint(OX, OY) + ']');
        AddJSONBoolean(P, 'enabled', M.MechanicalLayerEnabled);
        AddJSONBoolean(P, 'rigid_flex', B.IsRigidFlex);
        AddJSONInteger(P, 'substacks', B.LayerStack_V7.SubstackCount);
        for I := 0 to B.BoardOutline.PointCount - 1 do
        begin
            S := B.BoardOutline.Segments[I];
            LabelText := '[' + IntToStr(S.Kind) + ',' + BMPoint(S.vx-OX, S.vy-OY);
            if S.Kind = ePolySegmentArc then
                LabelText := LabelText + ',' + BMPoint(S.cx-OX, S.cy-OY) + ',' + IntToStr(S.Radius) +
                             ',' + UPFloat(S.Angle1) + ',' + UPFloat(S.Angle2);
            Outline.Add(LabelText + ']');
        end;
        It := B.BoardIterator_Create;
        try
            if Holes then
                It.AddFilter_ObjectSet(MkSet(eTrackObject, eArcObject, ePadObject, eViaObject, eRegionObject,
                    eFillObject, eComponentObject, ePolyObject, eNetObject, eComponentBodyObject))
            else It.AddFilter_ObjectSet(MkSet(eTrackObject, eArcObject, eRegionObject));
            It.AddFilter_LayerSet(AllLayers);
            It.AddFilter_Method(eProcessAll);
            Obj := It.FirstPCBObject;
            while Obj <> nil do
            begin
                if Obj.ObjectId = eNetObject then Nets.Add('"' + JSONEscapeString(Obj.Name) + '"')
                else if (Obj.ObjectId = eTrackObject) and (Obj.Layer = LayerID) then
                    Edges.Add('[' + BMPoint(Obj.X1-OX, Obj.Y1-OY) + ',' + BMPoint(Obj.X2-OX, Obj.Y2-OY) +
                        ',' + IntToStr(Obj.Width) + ']')
                else if (Obj.ObjectId = eArcObject) and (Obj.Layer = LayerID) then
                    Edges.Add('[' + BMPoint(Obj.XCenter-OX, Obj.YCenter-OY) + ',' + IntToStr(Obj.Radius) +
                        ',' + UPFloat(Obj.StartAngle) + ',' + UPFloat(Obj.EndAngle) + ',' + IntToStr(Obj.LineWidth) + ']')
                else if Obj.ObjectId = ePadObject then
                begin
                    Pad := Obj;
                    Cache := Pad.GetState_Cache;
                    NetName := '';
                    if Pad.Net <> nil then NetName := Pad.Net.Name;
                    Pads.Add('["' + JSONEscapeString(Pad.Name) + '",' + BMPoint(Pad.X-OX, Pad.Y-OY) + ',' +
                        BMPoint(Pad.TopXSize, Pad.TopYSize) + ',' + IntToStr(Pad.HoleSize) + ',' + UPBool(Pad.Plated) + ',' +
                        IntToStr(Pad.SolderMaskExpansion) + ',' + UPBool(not Pad.Moveable) + ',"' + JSONEscapeString(NetName) +
                        '",' + UPBool(Pad.Layer = eMultiLayer) + ',' + UPBool(Pad.TopShape = eRounded) + ',' +
                        UPBool(Cache.SolderMaskExpansionValid = eCacheManual) + ',' + UPBool(Pad.InComponent) + ',' +
                        IntToStr(Pad.HoleType) + ',' + IntToStr(Pad.Mode) + ']');
                end
                else
                begin
                    if Obj.ObjectId = eRegionObject then Reg := Obj;
                    if (Obj.ObjectId = eRegionObject) and (Reg.Kind = 3) then
                    begin
                        Points.Clear;
                        for I := 0 to Reg.MainContour.Count-1 do
                            Points.Add('[' + BMPoint(Reg.MainContour.x[I]-OX, Reg.MainContour.y[I]-OY) + ']');
                        Regions.Add(BuildJSONArray(Points));
                    end
                    else if Holes and ((Obj.Layer <= eBottomLayer) or (Obj.Layer = eMultiLayer) or
                        (Obj.Layer = eKeepOutLayer) or (Obj.ObjectId = eViaObject) or
                        (Obj.ObjectId = eComponentObject) or (Obj.ObjectId = eComponentBodyObject) or (Obj.ObjectId = eRegionObject)) then
                    begin
                        R := Obj.BoundingRectangle;
                        Obstacles.Add('[' + BMPoint(R.Left-OX, R.Bottom-OY) + ',' + BMPoint(R.Right-OX, R.Top-OY) + ']');
                    end;
                end;
                Obj := It.NextPCBObject;
            end;
        finally B.BoardIterator_Destroy(It); end;
        P.Add('"shape":' + BuildJSONArray(Outline));
        P.Add('"edges":' + BuildJSONArray(Edges));
        P.Add('"regions":' + BuildJSONArray(Regions));
        P.Add('"pads":' + BuildJSONArray(Pads));
        P.Add('"obstacles":' + BuildJSONArray(Obstacles));
        P.Add('"nets":' + BuildJSONArray(Nets));
        Result := StringReplace(StringReplace(BuildJSONObject(P), #13, '', REPLACEALL), #10, '', REPLACEALL);
    finally
        P.Free; Edges.Free; Outline.Free; Regions.Free; Points.Free; Pads.Free; Obstacles.Free; Nets.Free;
    end;
end;

function BMInt(Spec: TStringList; P: String): Integer;
begin
    Result := StrToInt(Spec.Values[P]);
end;

procedure BMOutline(B: IPCB_Board; Spec: TStringList; N: Integer);
var I: Integer; S: TPolySegment; P: String;
begin
    B.BoardOutline.BeginModify;
    try
        B.BoardOutline.PointCount := N;
        for I := 0 to N do
        begin
            P := 'shape.' + IntToStr(I mod N) + '.';
            S := TPolySegment;
            S.Kind := ePolySegmentLine;
            S.vx := B.XOrigin + BMInt(Spec, P+'x');
            S.vy := B.YOrigin + BMInt(Spec, P+'y');
            if Spec.Values[P+'r'] <> '' then
            begin
                S.Kind := ePolySegmentArc;
                S.cx := B.XOrigin + BMInt(Spec, P+'cx');
                S.cy := B.YOrigin + BMInt(Spec, P+'cy');
                S.Radius := BMInt(Spec, P+'r');
                S.Angle1 := SafeStrToFloat(Spec.Values[P+'a']);
                S.Angle2 := SafeStrToFloat(Spec.Values[P+'b']);
            end;
            B.BoardOutline.Segments[I] := S;
        end;
        B.BoardOutline.Invalidate;
    finally B.BoardOutline.EndModify; end;
    B.UpdateBoardOutline;
end;

procedure BMPlace(B: IPCB_Board; Spec: TStringList; P: String; LayerID: Integer; Net: IPCB_Net);
var
    Pad: IPCB_Pad;
    T: IPCB_Track;
    A: IPCB_Arc;
    Obj: IPCB_Primitive;
    Cache: IDispatch;
    X, Y, W: Integer;
begin
    X := B.XOrigin + BMInt(Spec, P+'x'); Y := B.YOrigin + BMInt(Spec, P+'y');
    W := BMInt(Spec, P+'w');
    if Spec.Values[P+'name'] <> '' then
    begin
        Pad := PCBServer.PCBObjectFactory(ePadObject, eNoDimension, eCreate_Default);
        Pad.Name := JSONUnescape(Spec.Values[P+'name']);
        Pad.Mode := ePadMode_Simple; Pad.Layer := eMultiLayer;
        Pad.X := X; Pad.Y := Y;
        Pad.Plated := Spec.Values['plated'] = '1';
        Pad.HoleType := 0; Pad.HoleSize := BMInt(Spec, 'drill');
        Pad.TopShape := eRounded; Pad.TopXSize := W; Pad.TopYSize := W;
        Pad.MidShape := eRounded; Pad.MidXSize := W; Pad.MidYSize := W;
        Pad.BotShape := eRounded; Pad.BotXSize := W; Pad.BotYSize := W;
        Cache := Pad.GetState_Cache;
        Cache.SolderMaskExpansion := BMInt(Spec, 'mask');
        Cache.SolderMaskExpansionValid := eCacheManual;
        Pad.SetState_Cache(Cache);
        Pad.Moveable := Spec.Values['locked'] <> '1';
        Pad.Net := Net;
        Obj := Pad;
    end
    else if Spec.Values[P+'r'] <> '' then
    begin
        A := PCBServer.PCBObjectFactory(eArcObject, eNoDimension, eCreate_Default);
        A.Layer := LayerID; A.XCenter := X; A.YCenter := Y;
        A.Radius := BMInt(Spec, P+'r'); A.LineWidth := W;
        A.StartAngle := SafeStrToFloat(Spec.Values[P+'a']);
        A.EndAngle := SafeStrToFloat(Spec.Values[P+'b']);
        Obj := A;
    end
    else
    begin
        T := PCBServer.PCBObjectFactory(eTrackObject, eNoDimension, eCreate_Default);
        T.Layer := LayerID; T.X1 := X; T.Y1 := Y;
        T.X2 := B.XOrigin + BMInt(Spec, P+'x2'); T.Y2 := B.YOrigin + BMInt(Spec, P+'y2');
        T.Width := W; Obj := T;
    end;
    B.AddPCBObject(Obj);
    PCBServer.SendMessageToRobots(B.I_ObjectAddress, c_Broadcast, PCBM_BoardRegisteration, Obj.I_ObjectAddress);
end;

function BMNet(B: IPCB_Board; Name: String): IPCB_Net;
var It: IPCB_BoardIterator; Net: IPCB_Net;
begin
    Result := nil;
    It := B.BoardIterator_Create;
    try
        It.AddFilter_ObjectSet(MkSet(eNetObject));
        It.AddFilter_LayerSet(AllLayers);
        It.AddFilter_Method(eProcessAll);
        Net := It.FirstPCBObject;
        while Net <> nil do
        begin
            if SameText(Net.Name, Name) then begin Result := Net; Break; end;
            Net := It.NextPCBObject;
        end;
    finally B.BoardIterator_Destroy(It); end;
end;

function ExecuteBoardMechanics(Request: TStringList; CanWrite: Boolean): String;
var
    Spec, P, Done: TStringList;
    B: IPCB_Board;
    Doc, Prior: IServerDocument;
    PriorProject: IProject;
    Net: IPCB_Net;
    M: IDispatch;
    Msg, SpecPath, Target, State, NetName: String;
    N, I, Num, ShapeCount, LayerID: Integer;
    Started, Holes, Rebuild, WasModified: Boolean;
begin
    Spec := TStringList.Create; P := TStringList.Create; Done := TStringList.Create;
    SpecPath := ''; Target := ''; Msg := ''; State := '';
    B := nil; Doc := nil; Prior := nil; PriorProject := nil;
    Started := False; WasModified := False; Net := nil;
    try
        try
            repeat
                for I := 0 to Request.Count-1 do
                    if Pos('"spec_file"', Request[I]) > 0 then SpecPath := JSONLineValue(Request[I]);
                Spec.LoadFromFile(SpecPath);
                Target := JSONUnescape(Spec.Values['board_path']);
                Num := BMInt(Spec, 'layer');
                Holes := Spec.Values['holes'] = '1';
                if not SameText(ExtractFileExt(Target), '.PcbDoc') or (Num < 1) or (Num > 16) then
                begin Msg := 'Invalid PcbDoc path or mechanical layer'; Break; end;
                Doc := FindOpenDocument(Target);
                if Doc = nil then begin Msg := 'Open the exact PcbDoc first'; Break; end;
                if not SameText(Doc.Kind, 'PCB') then begin Msg := 'Expected PCB editor'; Break; end;
                if Client.CurrentView <> nil then Prior := Client.CurrentView.OwnerDocument;
                PriorProject := GetWorkspace.DM_FocusedProject;
                WasModified := Doc.Modified;
                if Prior = nil then Client.ShowDocument(Doc)
                else if not SameText(Prior.FileName, Target) then Client.ShowDocument(Doc);
                B := FocusedBoard(0);
                if B = nil then begin Msg := 'Board unavailable'; Break; end;
                if NormalizedPath(B.FileName) <> NormalizedPath(Target) then
                begin Msg := 'Exact board focus mismatch: ' + B.FileName; Break; end;
                State := BMState(B, Num, Holes);
                if State = '' then begin Msg := 'Mechanical layer unavailable'; Break; end;
                if not CanWrite or (Spec.Values['apply'] <> '1') then Break;
                if State <> JSONUnescape(Spec.Values['expected']) then
                begin Msg := 'Board changed since preflight'; Break; end;
                N := BMInt(Spec, 'count');
                ShapeCount := BMInt(Spec, 'shape_count');
                Rebuild := Spec.Values['rebuild'] = '1';
                if (ShapeCount > 0) or Rebuild then
                    if B.IsRigidFlex or (B.LayerStack_V7.SubstackCount <> 1) then
                    begin Msg := 'Rigid-flex or multi-stack board refused'; Break; end;
                NetName := JSONUnescape(Spec.Values['net']);
                if NetName <> '' then
                begin
                    Net := BMNet(B, NetName);
                    if Net = nil then begin Msg := 'Net not found'; Break; end;
                end;
                M := B.LayerStack_V7.LayerObject_V7[ILayer.MechanicalLayer(Num)];
                LayerID := PCBLayerFromName('Mechanical ' + IntToStr(Num));
                PCBServer.PreProcess;
                try
                    Started := True;
                    if Spec.Values['enable'] = '1' then
                    begin
                        M.MechanicalLayerEnabled := True;
                        Done.Add('"enable_layer"');
                    end;
                    for I := 0 to N-1 do
                    begin
                        BMPlace(B, Spec, 'item.' + IntToStr(I) + '.', LayerID, Net);
                        Done.Add('"item.' + IntToStr(I) + '"');
                    end;
                    if ShapeCount > 0 then
                    begin
                        BMOutline(B, Spec, ShapeCount);
                        Done.Add('"board_shape"');
                    end;
                    if Rebuild then
                    begin
                        B.UpdateBoardOutline;
                        B.RebuildSplitBoardRegions(True);
                        Done.Add('"board_regions"');
                    end;
                finally
                    PCBServer.PostProcess;
                    Doc.SetModified(True);
                end;
            until True;
        except Msg := ExceptionMessage; end;
        if Started then
        begin
            State := '';
            try
                B.ViewManager_FullUpdate;
                State := BMState(B, Num, Holes);
            except Msg := Msg + ' Board readback failed: ' + ExceptionMessage; end;
        end;
        try
            if Prior <> nil then
                if NormalizedPath(Prior.FileName) <> NormalizedPath(Target) then Client.ShowDocument(Prior);
            if PriorProject <> nil then
                if GetWorkspace.DM_FocusedProject <> PriorProject then PriorProject.DM_SetAsCurrentProject;
        except Msg := Msg + ' Focus restore failed: ' + ExceptionMessage; end;
        AddJSONBoolean(P, 'success', Msg = '');
        if Msg <> '' then AddJSONProperty(P, 'error', Msg);
        AddJSONProperty(P, 'board_path', Target);
        AddJSONBoolean(P, 'saved', False);
        AddJSONBoolean(P, 'was_modified', WasModified);
        if Doc <> nil then AddJSONBoolean(P, 'is_modified', Doc.Modified);
        AddJSONBoolean(P, 'may_have_partial_changes', Started and (Msg <> ''));
        P.Add('"completed":' + BuildJSONArray(Done));
        AddJSONProperty(P, 'state', State);
        Result := BuildJSONObject(P);
    finally
        Spec.Free; P.Free; Done.Free;
    end;
end;
