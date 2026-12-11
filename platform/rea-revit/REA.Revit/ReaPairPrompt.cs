using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace REA.Revit
{
    /// <summary>"REA Spacio wants to link live to this Revit" — the user checks the code matches the browser and allows it.</summary>
    public sealed class ReaPairPrompt : Window
    {
        public ReaPairPrompt(ReaPairRequest req, string? document)
        {
            Title = "REA for Revit";
            Width = 440; SizeToContent = SizeToContent.Height;
            ResizeMode = ResizeMode.NoResize;
            WindowStartupLocation = WindowStartupLocation.CenterOwner;
            Topmost = true;
            Background = Brushes.White;
            var p = new StackPanel { Margin = new Thickness(22) };
            p.Children.Add(new TextBlock { Text = "Link REA Spacio to this Revit?", FontSize = 17, FontWeight = FontWeights.SemiBold, Foreground = Ui.Hex("#1F2733") });
            var s = ReaHandoffReader.Summarise(req.Handoff);
            p.Children.Add(Ui.Text($"{req.Origin} wants to send \"{s.Project}{(s.Option.Length > 0 ? " · " + s.Option : "")}\" to " +
                                   $"{(string.IsNullOrEmpty(document) ? "the open project" : document)} and keep it updated as the design changes.", 13, "#3B4352", 8, 12));
            p.Children.Add(Ui.Text("Allow only if your browser shows the same code:", 12.5, "#5B6576"));
            p.Children.Add(new TextBlock
            {
                Text = req.Code.Substring(0, 3) + " " + req.Code.Substring(3), FontSize = 32, FontWeight = FontWeights.Bold,
                Foreground = Ui.Hex("#1F2733"), Margin = new Thickness(0, 4, 0, 14),
            });
            p.Children.Add(Ui.Text($"{s.Buildings} building(s), {s.Levels} levels, {s.Homes} homes. REA builds native levels, walls, floors, rooms, windows and doors. Each update is one undo step; your own edits in Revit are kept.", 12, "#5B6576", 0, 14));
            var row = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
            var no = Ui.Btn("Decline", false, (o, e) => { DialogResult = false; });
            var yes = Ui.Btn("Allow", true, (o, e) => { DialogResult = true; }, 10);
            yes.IsDefault = true; no.IsCancel = true;
            row.Children.Add(no); row.Children.Add(yes);
            p.Children.Add(row);
            Content = p;
        }
    }
}
