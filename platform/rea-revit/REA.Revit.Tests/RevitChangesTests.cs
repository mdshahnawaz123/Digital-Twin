using REA.Revit;
using Xunit;

namespace ReaTests
{
    /// <summary>Changes made in Revit to REA elements, as offered to REA Spacio (Revit → REA Spacio).</summary>
    public class RevitChangesTests
    {
        private static ReaHandoff Sample() =>
            ReaHandoffReader.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "revit-handoff-sample.json")));

        /// <summary>What Revit shows right after REA built the sample: every level and facade wall exactly as asked.</summary>
        private static (List<ReaObservedLevel> levels, List<ReaObservedWall> walls) AsBuilt(ReaHandoff h)
        {
            var levels = h.Levels.Select(l => new ReaObservedLevel { SourceId = l.Id, Elevation = l.Elevation }).ToList();
            var walls = (from b in h.Buildings from bl in b.Levels from w in bl.ExteriorWalls
                         select new ReaObservedWall { SourceId = $"{b.Id}:{bl.LevelId}:ext:{w.Id}", Line = new Seg(w.Start[0], w.Start[1], w.End[0], w.End[1]) }).ToList();
            return (levels, walls);
        }

        [Fact]
        public void Nothing_to_offer_when_Revit_shows_what_REA_asked_for()
        {
            var h = Sample();
            var (lv, w) = AsBuilt(h);
            Assert.Empty(ReaChanges.Diff(h, lv, w));
        }

        [Fact]
        public void A_wall_stretched_along_its_line_by_a_join_is_not_a_design_change()
        {
            var h = Sample();
            var (lv, walls) = AsBuilt(h);
            var w1 = walls.First(x => x.SourceId.EndsWith(":LVL-00:ext:W1"));
            w1.Line = new Seg(w1.Line.X1 - 0.6, w1.Line.Y1, w1.Line.X2 + 0.3, w1.Line.Y2);     // ends moved, same line
            Assert.Empty(ReaChanges.Diff(h, lv, walls));
        }

        [Fact]
        public void A_facade_pushed_out_on_every_level_becomes_one_change_with_the_new_outer_face()
        {
            var h = Sample();
            var b = h.Buildings[0];
            var (lv, walls) = AsBuilt(h);
            foreach (var w in walls.Where(x => x.SourceId.StartsWith(b.Id + ":") && x.SourceId.EndsWith(":ext:W1")))
                w.Line = new Seg(w.Line.X1, w.Line.Y1 - 0.6, w.Line.X2, w.Line.Y2 - 0.6);          // south wall, 0.6 m further south
            var c = Assert.Single(ReaChanges.Diff(h, lv, walls));
            Assert.Equal("facade_moved", c.Kind);
            Assert.Equal($"facade:{b.Id}:W1", c.Id);
            Assert.Equal(0.6, c.Offset!.Value, 3);                  // outwards
            Assert.True(c.AllLevels);
            Assert.Equal(b.Levels.Count, c.SourceIds.Count);
            Assert.Equal(new[] { 15.0, 14.4 }, c.NewOuterStart);    // outer face was y = 15, now 14.4
            Assert.Equal(new[] { 55.0, 14.4 }, c.NewOuterEnd);
            Assert.Equal(new[] { 15.0, 15.0 }, c.OldOuterStart);
            Assert.Contains("0.60 m outwards on every level", c.Summary);
        }

        [Fact]
        public void A_facade_moved_on_one_level_only_says_so()
        {
            var h = Sample();
            var b = h.Buildings[0];
            var (lv, walls) = AsBuilt(h);
            var w = walls.First(x => x.SourceId == $"{b.Id}:{b.Levels[1].LevelId}:ext:W1");
            w.Line = new Seg(w.Line.X1, w.Line.Y1 + 0.5, w.Line.X2, w.Line.Y2 + 0.5);              // inwards
            var c = Assert.Single(ReaChanges.Diff(h, lv, walls));
            Assert.False(c.AllLevels);
            Assert.Equal(-0.5, c.Offset!.Value, 3);
            Assert.Equal(new[] { b.Levels[1].LevelName }, c.Levels);
            Assert.Contains("inwards", c.Summary);
        }

        [Fact]
        public void A_turned_wall_reports_its_angle()
        {
            var h = Sample();
            var b = h.Buildings[0];
            var (lv, walls) = AsBuilt(h);
            var w = walls.First(x => x.SourceId == $"{b.Id}:{b.Levels[0].LevelId}:ext:W1");
            w.Line = new Seg(w.Line.X1, w.Line.Y1, w.Line.X2, w.Line.Y2 - 1.0);                     // 40 m wall, end moved 1 m
            var c = Assert.Single(ReaChanges.Diff(h, lv, walls));
            Assert.InRange(Math.Abs(c.Rotation!.Value), 1.3, 1.5);
            Assert.Contains("turned", c.Summary);
        }

        [Fact]
        public void A_level_moved_in_Revit_is_offered_with_old_and_new_height()
        {
            var h = Sample();
            var (lv, walls) = AsBuilt(h);
            lv.First(l => l.SourceId == "LVL-02").Elevation += 0.3;
            var c = Assert.Single(ReaChanges.Diff(h, lv, walls));
            Assert.Equal("level:LVL-02", c.Id);
            Assert.Equal(h.Levels.First(l => l.Id == "LVL-02").Elevation + 0.3, c.NewElevation!.Value, 3);
            Assert.Contains("moved from", c.Summary);
        }

        [Fact]
        public void Keeping_REAs_version_puts_back_the_level_or_the_walls_of_that_building_and_level()
        {
            var h = Sample();
            var b = h.Buildings[0];
            var (lv, walls) = AsBuilt(h);
            lv.First(l => l.SourceId == "LVL-02").Elevation += 0.3;
            foreach (var w in walls.Where(x => x.SourceId.StartsWith(b.Id + ":") && x.SourceId.EndsWith(":ext:W1")))
                w.Line = new Seg(w.Line.X1, w.Line.Y1 - 0.6, w.Line.X2, w.Line.Y2 - 0.6);
            var pending = ReaChanges.Diff(h, lv, walls);
            var p = ReaChanges.RestorePrefixes(pending, new[] { $"facade:{b.Id}:W1" });
            Assert.Equal(b.Levels.Count, p.Count);
            Assert.All(p, x => Assert.EndsWith(":ext:", x));
            Assert.True(ReaChanges.MatchesPrefix(p, $"{b.Id}:{b.Levels[0].LevelId}:ext:W4"));    // the stretched neighbour too
            Assert.False(ReaChanges.MatchesPrefix(p, $"{b.Id}:{b.Levels[0].LevelId}:floor0"));
            Assert.Equal(new[] { "LVL-02" }, ReaChanges.RestorePrefixes(pending, new[] { "level:LVL-02" }));
            Assert.True(ReaChanges.MatchesPrefix(new HashSet<string> { "LVL-02" }, "LVL-02"));
            Assert.False(ReaChanges.MatchesPrefix(new HashSet<string> { "LVL-02" }, "LVL-020"));
            Assert.Empty(ReaChanges.RestorePrefixes(pending, new[] { "facade:nope:W9" }));
        }

        [Theory]
        [InlineData("{\"ids\":[\"level:LVL-02\",\"facade:B1:W3\"]}", 2)]
        public void Restore_requests_are_read(string body, int n) => Assert.Equal(n, ReaLinkServer.ParseIds(body).Length);

        [Theory]
        [InlineData("")]
        [InlineData("{}")]
        [InlineData("{\"ids\":[]}")]
        [InlineData("{\"ids\":[1,2]}")]
        [InlineData("{\"ids\":\"level:LVL-02\"}")]
        public void Bad_restore_requests_are_refused(string body) =>
            Assert.ThrowsAny<Exception>(() => ReaLinkServer.ParseIds(body));
    }
}

namespace ReaTests
{
    using System.Net;
    using System.Text;
    using Newtonsoft.Json.Linq;

    public class RevitChangesEndpointTests
    {
        private const string Origin = "https://spacio.reaspacio.duckdns.org";
        private static readonly int[] Ports = { 47190, 47191, 47192, 47193, 47194 };
        private static string Fixture() => File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "revit-handoff-sample.json"));

        private static async Task<HttpResponseMessage> Req(HttpMethod m, int port, string path, string? code = null, string? session = null, string? body = null)
        {
            using var c = new HttpClient { Timeout = TimeSpan.FromSeconds(30) };
            var r = new HttpRequestMessage(m, $"http://127.0.0.1:{port}{path}");
            if (body != null) r.Content = new StringContent(body, Encoding.UTF8, "application/json");
            r.Headers.Add("Origin", Origin);
            if (code != null) r.Headers.Add("X-REA-Pair-Code", code);
            if (session != null) r.Headers.Add("X-REA-Session", session);
            return await c.SendAsync(r);
        }

        [Fact]
        public async Task Changes_and_restore_need_the_live_session()
        {
            using var s = ReaLinkServer.Start(ports: Ports);
            s.Approve = _ => Task.FromResult(true);
            string[]? restored = null;
            s.ChangesJson = () => "{\"ok\":true,\"changes\":[{\"id\":\"level:LVL-02\",\"kind\":\"level_moved\"}]}";
            s.Restore = ids => { restored = ids; return ids.Contains("level:LVL-02"); };

            // not linked: refused
            Assert.NotEqual(HttpStatusCode.OK, (await Req(HttpMethod.Get, s.Port, "/rea/changes")).StatusCode);
            Assert.Equal(HttpStatusCode.Unauthorized, (await Req(HttpMethod.Get, s.Port, "/rea/changes", session: "f00d")).StatusCode);

            var pair = await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "482913", body: Fixture());
            var session = (string)JObject.Parse(await pair.Content.ReadAsStringAsync())["session"]!;

            var r = await Req(HttpMethod.Get, s.Port, "/rea/changes", session: session);
            Assert.Equal(HttpStatusCode.OK, r.StatusCode);
            Assert.Equal("level:LVL-02", (string)JObject.Parse(await r.Content.ReadAsStringAsync())["changes"]![0]!["id"]!);

            Assert.Equal(HttpStatusCode.Accepted, (await Req(HttpMethod.Post, s.Port, "/rea/changes/restore", session: session, body: "{\"ids\":[\"level:LVL-02\"]}")).StatusCode);
            Assert.Equal(new[] { "level:LVL-02" }, restored);
            Assert.Equal(HttpStatusCode.NotFound, (await Req(HttpMethod.Post, s.Port, "/rea/changes/restore", session: session, body: "{\"ids\":[\"facade:x:W1\"]}")).StatusCode);
            Assert.Equal(HttpStatusCode.BadRequest, (await Req(HttpMethod.Post, s.Port, "/rea/changes/restore", session: session, body: "nonsense")).StatusCode);
        }
    }
}
