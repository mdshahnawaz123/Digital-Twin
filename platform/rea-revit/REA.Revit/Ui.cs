using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace REA.Revit
{
    /// <summary>Small helpers for the windows, which are built in code (no XAML) with one look.</summary>
    internal static class Ui
    {
        public static SolidColorBrush Hex(string hex) => new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));

        public static TextBlock Text(string s, double size, string color, double top = 0, double bottom = 0) =>
            new TextBlock { Text = s, FontSize = size, Foreground = Hex(color), TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, top, 0, bottom) };

        public static Button Btn(string text, bool primary, RoutedEventHandler click, double left = 0)
        {
            var b = new Button
            {
                Content = text, Height = 34, Padding = new Thickness(14, 0, 14, 0), Margin = new Thickness(left, 0, 0, 0), FontWeight = FontWeights.SemiBold,
                Background = primary ? Hex("#C98A12") : Brushes.White, Foreground = primary ? Brushes.White : Hex("#1F2733"),
                BorderBrush = Hex("#D5DBE5"), BorderThickness = new Thickness(primary ? 0 : 1),
            };
            b.Click += click;
            return b;
        }

        public static CheckBox Check(Panel p, string label, bool on)
        {
            var c = new CheckBox { Content = label, IsChecked = on, Margin = new Thickness(0, 3, 8, 3) };
            p.Children.Add(c);
            return c;
        }

        public static TextBox Num(Panel p, string label, double value)
        {
            var sp = new StackPanel { Margin = new Thickness(0, 3, 10, 3) };
            sp.Children.Add(new TextBlock { Text = label, FontSize = 12, Foreground = Hex("#5B6576") });
            var tb = new TextBox { Text = value.ToString(CultureInfo.InvariantCulture), Height = 26, VerticalContentAlignment = VerticalAlignment.Center };
            sp.Children.Add(tb);
            p.Children.Add(sp);
            return tb;
        }

        public static double Mm(TextBox t, double fallbackMm, double min, double max)
        {
            if (!double.TryParse(t.Text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) &&
                !double.TryParse(t.Text.Trim(), NumberStyles.Float, CultureInfo.CurrentCulture, out v)) v = fallbackMm;
            if (v != 0 && (v < min || v > max)) v = fallbackMm;
            return v / 1000.0;
        }
    }
}
