{ Shared by the full installer, its uninstaller and the update-only package.
  Keep these colors in sync with STREAM_DESK in the desktop application. }
var
  RoadMap: TBitmapImage;
  RoadLabels: array[0..4] of String;
  RoadCount: Integer;
  RoadLight: Boolean;

procedure LoadRoadTheme;
var
  ConfigPath, Line: String;
  Lines: TArrayOfString;
  I: Integer;
begin
  { With no profile, follow Windows. The app stores one JSON key per line.
    Never log settings or write to an existing profile while loading the UI. }
  RoadLight := not IsDarkInstallMode;
  ConfigPath := ExpandConstant('{%USERPROFILE}\SMWStreamTrackerConfig.json');
  try
    if not FileExists(ConfigPath) then Exit;
    if not LoadStringsFromFile(ConfigPath, Lines) then Exit;
    RoadLight := False;  { The tracker defaults to dark on older profiles. }
    for I := 0 to GetArrayLength(Lines) - 1 do
    begin
      Line := Trim(Lines[I]);
      if Pos('"ui_theme"', Line) = 1 then
      begin
        StringChangeEx(Line, ' ', '', True);
        StringChangeEx(Line, #9, '', True);
        RoadLight := (Lowercase(Line) = '"ui_theme":"light"') or
                     (Lowercase(Line) = '"ui_theme":"light",');
        Exit;
      end;
    end;
  except
    RoadLight := not IsDarkInstallMode;
  end;
end;

function RoadColor(Dark, Light: String): TColor;
begin
  if RoadLight then Result := StrToColor(Light)
  else Result := StrToColor(Dark);
end;

function StreamDeskBackground: TColor;
begin
  Result := RoadColor('#100F20', '#F2F0FB');
end;

function StreamDeskSurface: TColor;
begin
  Result := RoadColor('#1B192E', '#FFFFFF');
end;

function StreamDeskSurfaceRaised: TColor;
begin
  Result := RoadColor('#28243F', '#EDE9FA');
end;

function StreamDeskSurfaceSelected: TColor;
begin
  Result := RoadColor('#403561', '#DED5FB');
end;

function StreamDeskText: TColor;
begin
  Result := RoadColor('#FBFAFF', '#211C39');
end;

function StreamDeskMutedText: TColor;
begin
  Result := RoadColor('#C4BFDC', '#5F577A');
end;

function StreamDeskGreen: TColor;
begin
  Result := RoadColor('#71EDD0', '#08695F');
end;

function RoadLilac: TColor;
begin
  Result := RoadColor('#D3BDFF', '#6337A7');
end;

procedure RoadLabel(Control: TNewStaticText; Ink: TColor);
begin
  { Keep the styled client painter. With seClient removed, Windows draws
    black labels even when Font.Color is set for the dark background. }
  Control.StyleElements := Control.StyleElements - [seFont];
  Control.ParentColor := True;
  Control.Font.Color := Ink;
end;

procedure RoadPanel(Panel: TPanel; Background: TColor);
begin
  Panel.StyleElements := Panel.StyleElements - [seClient];
  Panel.ParentBackground := False;
  Panel.ParentColor := False;
  Panel.Color := Background;
end;

procedure RoadPage(Page: TNewNotebookPage);
begin
  Page.StyleElements := Page.StyleElements - [seClient];
  Page.Color := StreamDeskBackground;
end;

procedure CreateRoadMap(Parent: TWinControl; X, Y, W, H, Count: Integer);
begin
  RoadCount := Count;
  RoadMap := TBitmapImage.Create(Parent);
  RoadMap.Parent := Parent;
  RoadMap.AutoSize := False;
  RoadMap.SetBounds(X, Y, W, H);
  RoadMap.Bitmap.Width := W;
  RoadMap.Bitmap.Height := H;
end;

{ Each checkpoint is set by a wizard event. The normal progress bar still
  presents actual download and file copy progress within the install step. }
procedure RoadStep(Stage: Integer; Failed: Boolean);
var
  Canvas: TCanvas;
  I, X, Y, R, Gap, W, H, Dot, Diameter, TextY: Integer;
  Edge, Ink, Accent: TColor;
  Symbol: String;
begin
  if RoadMap = nil then Exit;
  Canvas := RoadMap.Bitmap.Canvas;
  W := RoadMap.Width;
  H := RoadMap.Height;
  Gap := W div RoadCount;
  Y := ScaleY(15);
  R := ScaleY(8);
  Edge := RoadColor('#5A507C', '#ACA1CE');
  Accent := RoadColor('#FFD576', '#895900');
  if Failed then Accent := RoadColor('#FF909F', '#B23354');
  Canvas.Brush.Color := StreamDeskBackground;
  Canvas.Pen.Color := StreamDeskBackground;
  Canvas.Rectangle(0, 0, W, H);
  Canvas.Brush.Color := StreamDeskSurface;
  Canvas.Pen.Color := RoadColor('#3A3654', '#D7D0EA');
  Canvas.RoundRect(0, 0, W, H, ScaleX(14), ScaleY(14));
  Diameter := ScaleY(4);
  for I := 0 to RoadCount - 1 do
  begin
    X := Gap div 2 + Gap * I;
    if I < RoadCount - 1 then
    begin
      if I < Stage then Canvas.Pen.Color := StreamDeskGreen
      else Canvas.Pen.Color := Edge;
      Canvas.Brush.Color := Canvas.Pen.Color;
      for Dot := 1 to 9 do
        Canvas.Ellipse(X + Gap * Dot div 10 - Diameter div 2, Y - Diameter div 2,
                       X + Gap * Dot div 10 + Diameter div 2, Y + Diameter div 2);
    end;
    Canvas.Brush.Color := StreamDeskSurfaceRaised;
    Canvas.Pen.Color := Edge;
    Ink := StreamDeskMutedText;
    if (I < Stage) or ((I = Stage) and (Stage = RoadCount - 1)) then
    begin
      Canvas.Brush.Color := StreamDeskGreen;
      Canvas.Pen.Color := StreamDeskGreen;
      Ink := StreamDeskGreen;
    end
    else if I = Stage then
    begin
      Canvas.Pen.Color := Accent;
      Ink := Accent;
    end;
    Canvas.Ellipse(X - R, Y - R, X + R + 1, Y + R + 1);
    if I <= Stage then
    begin
      Canvas.Font.Name := 'Segoe UI Symbol';
      Canvas.Font.Style := [fsBold];
      Canvas.Font.Height := -ScaleY(13);
      Canvas.Font.Color := StreamDeskBackground;
      Symbol := '✓';
      if (I = Stage) and (Stage < RoadCount - 1) then
      begin
        Canvas.Font.Color := Accent;
        Symbol := '★';
        if Failed then Symbol := '!';
      end;
      Canvas.Brush.Style := bsClear;
      Canvas.TextOut(X - Canvas.TextWidth(Symbol) div 2, Y - Canvas.TextHeight(Symbol) div 2, Symbol);
      Canvas.Brush.Style := bsSolid;
    end;
    Canvas.Font.Name := 'Segoe UI';
    Canvas.Font.Color := Ink;
    Canvas.Font.Style := [fsBold];
    Canvas.Font.Height := -ScaleY(13);
    while (Canvas.TextWidth(RoadLabels[I]) > Gap - ScaleX(6)) and
          (-Canvas.Font.Height > ScaleY(10)) do
      Canvas.Font.Height := Canvas.Font.Height + 1;
    TextY := Y + R + (H - Y - R - Canvas.TextHeight(RoadLabels[I])) div 2;
    Canvas.Brush.Color := StreamDeskSurface;
    Canvas.TextOut(X - Canvas.TextWidth(RoadLabels[I]) div 2, TextY, RoadLabels[I]);
  end;
  RoadMap.Repaint;
end;

{ Keep the first-run and completion messages centred and wrapped even when
  the language needs multiple lines or Inno has reduced the window height. }
procedure RoadMessage(Page: TNewNotebookPage; Heading, Body: TNewStaticText);
begin
  Heading.AutoSize := False;
  Heading.WordWrap := True;
  Heading.Alignment := taCenter;
  Heading.Top := ScaleY(12);
  Heading.Left := ScaleX(18);
  Heading.Width := Page.ClientWidth - ScaleX(36);
  Heading.Font.Size := 16;
  Heading.Font.Style := [fsBold];
  RoadLabel(Heading, RoadLilac);
  Heading.AdjustHeight;
  Body.AutoSize := False;
  Body.WordWrap := True;
  Body.Alignment := taCenter;
  Body.Left := Heading.Left;
  Body.Width := Heading.Width;
  Body.Top := Heading.Top + Heading.Height + ScaleY(10);
  RoadLabel(Body, StreamDeskText);
  Body.AdjustHeight;
end;

procedure ConfigureStarRoad(MinContentHeight: Integer);
var
  Banner: TBitmapImage;
  BannerFile: String;
  ImageWidth, ImageHeight, MaxHeight, MapHeight, Space, ContentTop, ContentBottom: Integer;
begin
  LoadRoadTheme;
  WizardForm.StyleElements := WizardForm.StyleElements - [seClient];
  WizardForm.Color := StreamDeskBackground;
  RoadPanel(WizardForm.MainPanel, StreamDeskSurface);
  RoadPage(WizardForm.WelcomePage);
  RoadPage(WizardForm.InnerPage);
  RoadPage(WizardForm.LicensePage);
  RoadPage(WizardForm.InfoBeforePage);
  RoadPage(WizardForm.SelectDirPage);
  RoadPage(WizardForm.SelectProgramGroupPage);
  RoadPage(WizardForm.SelectTasksPage);
  RoadPage(WizardForm.ReadyPage);
  RoadPage(WizardForm.PreparingPage);
  RoadPage(WizardForm.InstallingPage);
  RoadPage(WizardForm.InfoAfterPage);
  RoadPage(WizardForm.FinishedPage);
  RoadLabel(WizardForm.PageNameLabel, RoadLilac);
  RoadLabel(WizardForm.PageDescriptionLabel, StreamDeskText);
  RoadLabel(WizardForm.PreparingLabel, StreamDeskText);
  RoadLabel(WizardForm.StatusLabel, StreamDeskGreen);
  RoadLabel(WizardForm.FileNameLabel, StreamDeskMutedText);
  RoadLabel(WizardForm.ReadyLabel, StreamDeskText);
  RoadLabel(WizardForm.SelectTasksLabel, StreamDeskText);
  RoadLabel(WizardForm.InfoBeforeClickLabel, StreamDeskText);
  RoadLabel(WizardForm.InfoAfterClickLabel, StreamDeskText);
  WizardForm.LicenseMemo.StyleElements := [seBorder];
  { The localized third-party notices are plain text. RichEdit keeps
    its original black text even when the wizard changes Font.Color. }
  WizardForm.InfoBeforeMemo.UseRichEdit := False;
  WizardForm.InfoBeforeMemo.ScrollBars := ssVertical;
  WizardForm.InfoBeforeMemo.StyleElements := [seBorder];
  WizardForm.InfoAfterMemo.StyleElements := [seBorder];
  WizardForm.ReadyMemo.StyleElements := [seBorder];
  WizardForm.PreparingMemo.StyleElements := [seBorder];
  WizardForm.PreparingMemo.Color := StreamDeskSurface;
  WizardForm.PreparingMemo.Font.Color := StreamDeskText;
  WizardForm.LicenseMemo.Color := StreamDeskSurface;
  WizardForm.LicenseMemo.Font.Color := StreamDeskText;
  WizardForm.InfoBeforeMemo.Color := StreamDeskSurface;
  WizardForm.InfoBeforeMemo.Font.Color := StreamDeskText;
  WizardForm.InfoAfterMemo.Color := StreamDeskSurface;
  WizardForm.InfoAfterMemo.Font.Color := StreamDeskText;
  WizardForm.ReadyMemo.Color := StreamDeskSurface;
  WizardForm.ReadyMemo.Font.Color := StreamDeskText;
  WizardForm.NextButton.Font.Style := [fsBold];
  WizardForm.BackButton.Font.Style := [fsBold];
  WizardForm.CancelButton.Font.Style := [fsBold];
  WizardForm.WizardBitmapImage.Visible := False;
  WizardForm.WizardBitmapImage2.Visible := False;
  WizardForm.WizardSmallBitmapImage.Visible := False;

  { Reserve the form fields first. On short displays shrink the art, then
    omit it if necessary, never the choices or navigation buttons. }
  Space := ScaleY(8);
  MapHeight := ScaleY(48);
  ContentBottom := WizardForm.NextButton.Top - Space;
  ContentTop := Space;
  MaxHeight := ContentBottom - ScaleY(MinContentHeight) - MapHeight - 3 * Space;
  if MaxHeight >= ScaleY(50) then
  begin
    if RoadLight then BannerFile := ExpandConstant('{tmp}\star_road_banner_light.png')
    else BannerFile := ExpandConstant('{tmp}\star_road_banner.png');
    ExtractTemporaryFile(ExtractFileName(BannerFile));
    Banner := TBitmapImage.Create(WizardForm);
    Banner.Parent := WizardForm;
    Banner.AutoSize := False;
    Banner.BackColor := StreamDeskBackground;
    Banner.Center := True;
    Banner.Stretch := True;
    Banner.PngImage.LoadFromFile(BannerFile);
    ImageWidth := WizardForm.ClientWidth - ScaleX(24);
    ImageHeight := MulDiv(ImageWidth, Banner.PngImage.Height, Banner.PngImage.Width);
    if ImageHeight > MaxHeight then
    begin
      ImageHeight := MaxHeight;
      ImageWidth := MulDiv(ImageHeight, Banner.PngImage.Width, Banner.PngImage.Height);
    end;
    Banner.SetBounds((WizardForm.ClientWidth - ImageWidth) div 2, ContentTop, ImageWidth, ImageHeight);
    ContentTop := ContentTop + ImageHeight + Space;
  end;
  if ContentBottom - ContentTop - MapHeight - Space >= ScaleY(MinContentHeight) then
  begin
    CreateRoadMap(WizardForm, ScaleX(12), ContentTop, WizardForm.ClientWidth - ScaleX(24), MapHeight, 5);
    ContentTop := ContentTop + MapHeight + Space;
    RoadStep(0, False);
  end;
  WizardForm.OuterNotebook.Left := ScaleX(12);
  WizardForm.OuterNotebook.Width := WizardForm.ClientWidth - ScaleX(24);
  WizardForm.OuterNotebook.Top := ContentTop;
  WizardForm.OuterNotebook.Height := ContentBottom - ContentTop;
  RoadMessage(WizardForm.WelcomePage, WizardForm.WelcomeLabel1, WizardForm.WelcomeLabel2);
  RoadMessage(WizardForm.FinishedPage, WizardForm.FinishedHeadingLabel, WizardForm.FinishedLabel);
end;
