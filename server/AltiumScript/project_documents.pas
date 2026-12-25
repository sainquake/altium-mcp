function ExecuteProjectDocuments(Request: TStringList): String;
var
    Spec, Props, Sources, Prior, Skipped, Pending, Present, Added, Rejected: TStringList;
    Project, Previous: IProject;
    Doc: IServerDocument;
    SpecPath, Target, Path, Kind, Msg, Reason, FocusPath: String;
    I, N, Matches: Integer;
    Started, DryRun, Clean: Boolean;
begin
    Spec := TStringList.Create; Props := TStringList.Create;
    Sources := TStringList.Create; Prior := TStringList.Create;
    Skipped := TStringList.Create; Pending := TStringList.Create;
    Present := TStringList.Create; Added := TStringList.Create; Rejected := TStringList.Create;
    Project := nil; Started := False; DryRun := True; Target := ''; Msg := ''; SpecPath := ''; FocusPath := '';
    try
        try
            repeat
                for I := 0 to Request.Count - 1 do
                    if Pos('"spec_file"', Request[I]) > 0 then SpecPath := JSONLineValue(Request[I]);
                Spec.LoadFromFile(SpecPath);
                Target := JSONUnescape(Spec.Values['project_path']);
                DryRun := Spec.Values['dry_run'] = '1';
                Clean := Spec.Values['require_clean'] = '1';
                N := StrToIntDef(Spec.Values['count'], 0);
                if (N < 1) or (N > 500) or not FileExists(Target) or
                    not (SameText(ExtractFileExt(Target), '.PrjPcb') or SameText(ExtractFileExt(Target), '.LibPkg')) then
                begin Msg := 'Invalid project or document count'; Break; end;
                Project := DocumentProject(Target);
                if Project = nil then begin Msg := 'Exact project must be open exactly once'; Break; end;
                Previous := GetWorkspace.DM_FocusedProject;
                if Previous <> nil then FocusPath := Previous.DM_ProjectFullPath;
                CollectProjectMembers(Project, True, Prior, Skipped);
                Sources.Assign(Prior);
                for I := 0 to N - 1 do
                begin
                    Path := JSONUnescape(Spec.Values['path.' + IntToStr(I)]);
                    Kind := ProjectMemberKind(Path);
                    Matches := DocumentMembership(Project, Path);
                    Reason := '';
                    if not FileExists(Path) then Reason := 'File missing'
                    else if (Kind = '') or (SameText(ExtractFileExt(Target), '.LibPkg') and
                        (Kind <> 'SCHLIB') and (Kind <> 'PCBLIB')) then Reason := 'Incompatible document kind'
                    else if (Matches > 1) or (ClosePathIndex(Pending, Path) >= 0) then Reason := 'Ambiguous membership';
                    if Reason <> '' then Rejected.Add('{"path":"' + JSONEscapeString(Path) + '","reason":"' + Reason + '"}')
                    else if Matches = 1 then Present.Add(Path)
                    else Pending.Add(Path);
                end;
                if Rejected.Count > 0 then begin Msg := 'Batch preflight refused'; Break; end;
                if Clean then
                begin
                    Sources.AddStrings(Pending);
                    for I := 0 to Sources.Count - 1 do
                    begin
                        Path := Sources[I];
                        if not FileExists(Path) then begin Msg := 'Cannot save with missing source: ' + Path; Break; end;
                        Doc := FindOpenDocument(Path);
                        if Doc <> nil then
                            if Doc.Modified then begin Msg := 'Cannot save with modified source: ' + Path; Break; end;
                    end;
                    Sources.Assign(Prior);
                    if Msg <> '' then Break;
                end;
                if DryRun then Break;
                for I := 0 to Pending.Count - 1 do
                begin
                    Path := Pending[I];
                    Started := True;
                    Project.DM_AddSourceDocument(Path);
                    if DocumentMembership(Project, Path) <> 1 then
                    begin Msg := 'Membership readback failed: ' + Path; Break; end;
                end;
            until True;
        except Msg := ExceptionMessage; end;
        if Started then
        begin
            try
                CollectProjectMembers(Project, True, Sources, Skipped);
                for I := 0 to Pending.Count - 1 do
                    if ClosePathIndex(Sources, Pending[I]) >= 0 then Added.Add(Pending[I]);
                if FocusPath <> '' then
                begin
                    Previous := DocumentProject(FocusPath);
                    if Previous <> nil then Previous.DM_SetAsCurrentProject;
                end;
            except Msg := 'Project readback or focus restore failed: ' + ExceptionMessage; end;
        end;
        AddJSONBoolean(Props, 'success', Msg = '');
        if Msg <> '' then AddJSONProperty(Props, 'error', Msg);
        AddJSONBoolean(Props, 'saved', False);
        AddJSONBoolean(Props, 'dry_run', DryRun);
        AddJSONBoolean(Props, 'may_have_partial_changes', Started and (Msg <> ''));
        AddJSONProperty(Props, 'project_path', Target);
        Props.Add('"before":' + ClosePathsJSON(Prior));
        Props.Add('"source_paths":' + ClosePathsJSON(Sources));
        Props.Add('"planned":' + ClosePathsJSON(Pending));
        Props.Add('"added":' + ClosePathsJSON(Added));
        Props.Add('"already_present":' + ClosePathsJSON(Present));
        Props.Add('"rejected":' + BuildJSONArray(Rejected));
        Props.Add('"skipped_documents":' + BuildJSONArray(Skipped));
        Result := BuildJSONObject(Props);
    finally
        Spec.Free; Props.Free; Sources.Free; Prior.Free; Skipped.Free;
        Pending.Free; Present.Free; Added.Free; Rejected.Free;
    end;
end;
