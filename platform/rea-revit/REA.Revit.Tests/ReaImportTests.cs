using System.Net;
using System.Net.Http;
using System.Text;
using Newtonsoft.Json.Linq;
using REA.Revit;
using Xunit;

namespace ReaTests
{
    public class HandoffReaderTests
    {
        private static string Fixture() => File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "revit-handoff-sample.json"));

        [Fact]
        public void Reads_the_REA_Spacio_sample()
        {
            var h = ReaHandoffReader.Parse(Fixture());
            Assert.Equal(2, h.Buildings.Count);
            Assert.Equal(8, h.Levels.Count);
            var s = ReaHandoffReader.Summarise(h);
            Assert.True(s.Homes > 0 && s.Rooms > s.Homes && s.Windows > 0 && s.GridLines > 0);
            Assert.True(s.AssumedThickness);              // the sample uses the assumed 0.35 m wall
            Assert.Equal("B1-L00-U001", h.Buildings[0].Levels[0].Units[0].UnitId);
        }

        [Theory]
        [InlineData("")]
        [InlineData("not json")]
        [InlineData("{\"schema\":\"something-else\",\"units\":\"metres\"}")]
        [InlineData("{\"schema\":\"rea-spacio-revit-handoff/1.0\",\"units\":\"feet\"}")]
        [InlineData("{\"schema\":\"rea-spacio-revit-handoff/1.0\",\"units\":\"metres\",\"buildings\":[]}")]
        public void Refuses_wrong_files_with_a_message(string json)
        {
            var ex = Assert.Throws<ReaHandoffException>(() => ReaHandoffReader.Parse(json));
            Assert.False(string.IsNullOrWhiteSpace(ex.Message));
        }

        [Fact]
        public void Refuses_coordinates_far_from_the_origin()
        {
            var j = JObject.Parse(Fixture());
            j["buildings"]![0]!["levels"]![0]!["exterior_walls"]![0]!["start"] = new JArray(1e9, 0);
            Assert.Throws<ReaHandoffException>(() => ReaHandoffReader.Parse(j.ToString()));
        }

        [Fact]
        public void Refuses_impossible_storey_heights_and_wall_thickness()
        {
            var j = JObject.Parse(Fixture());
            j["buildings"]![0]!["levels"]![0]!["storey_height_m"] = 0;
            Assert.Throws<ReaHandoffException>(() => ReaHandoffReader.Parse(j.ToString()));
            j = JObject.Parse(Fixture());
            j["buildings"]![0]!["levels"]![0]!["exterior_walls"]![0]!["thickness_m"] = 9;
            Assert.Throws<ReaHandoffException>(() => ReaHandoffReader.Parse(j.ToString()));
        }
    }

    public class GeometryTests
    {
        private static ReaLoop Loop(params double[] xy)
        {
            var l = new ReaLoop();
            for (int i = 0; i < xy.Length; i += 2) l.Outer.Add(new[] { xy[i], xy[i + 1] });
            return l;
        }

        [Fact]
        public void Clean_drops_closing_duplicate_and_collinear_points()
        {
            var c = ReaGeometry.Clean(new[] { new[] { 0d, 0 }, new[] { 5d, 0 }, new[] { 10d, 0 }, new[] { 10d, 10 }, new[] { 0d, 10 }, new[] { 0d, 0 } });
            Assert.Equal(4, c.Count);
        }

        [Fact]
        public void Interior_point_of_an_L_shape_is_inside_it()
        {
            var l = Loop(0, 0, 10, 0, 10, 2, 2, 2, 2, 10, 0, 10);       // centroid lies outside the L
            var p = ReaGeometry.InteriorPoint(l);
            Assert.True(ReaGeometry.InsideLoop(l, p[0], p[1]));
        }

        [Fact]
        public void Interior_point_avoids_holes()
        {
            var l = Loop(0, 0, 10, 0, 10, 10, 0, 10);
            l.Holes.Add(new List<double[]> { new[] { 2d, 2 }, new[] { 8d, 2 }, new[] { 8d, 8 }, new[] { 2d, 8 } });
            var p = ReaGeometry.InteriorPoint(l);
            Assert.True(ReaGeometry.InsideLoop(l, p[0], p[1]));
        }

        [Fact]
        public void Shared_edge_of_two_neighbours_becomes_one_wall()
        {
            var a = new Seg(5, 0, 5, 10); var b = new Seg(5, 10, 5, 0);
            var m = ReaGeometry.Merge(new[] { a, b });
            Assert.Single(m);
            Assert.Equal(10, m[0].Length, 3);
        }

        [Fact]
        public void Edges_along_an_exterior_wall_are_removed_and_the_rest_kept()
        {
            var ext = new[] { new Seg(0, -0.2, 10, -0.2) };              // wall centreline 0.2 m outside the home edge
            var left = ReaGeometry.Subtract(new Seg(-5, 0, 15, 0), ext, 0.6);
            Assert.Equal(2, left.Count);                                  // the 5 m stubs either side stay
            Assert.All(left, s => Assert.True(s.Length > 4.9 && s.Length < 5.1));
            Assert.Empty(ReaGeometry.Subtract(new Seg(1, 0, 9, 0), ext, 0.6));
            Assert.Single(ReaGeometry.Subtract(new Seg(1, 0, 9, 0), ext, 0.1)); // too far away: kept
        }

        [Fact]
        public void Open_plan_rooms_get_a_separation_line_and_bedrooms_get_walls()
        {
            var u = new ReaUnit { UnitId = "U1", Outline = { Loop(0, 0, 12, 0, 12, 8, 0, 8) } };
            u.Rooms.Add(new ReaRoom { Name = "Living", Kind = "living", Outline = { Loop(0, 0, 6, 0, 6, 8, 0, 8) } });
            u.Rooms.Add(new ReaRoom { Name = "Kitchen", Kind = "kitchen", Outline = { Loop(6, 0, 9, 0, 9, 8, 6, 8) } });
            u.Rooms.Add(new ReaRoom { Name = "Bedroom", Kind = "bedroom", Outline = { Loop(9, 0, 12, 0, 12, 8, 9, 8) } });
            var lv = new ReaBuildingLevel { Units = { u }, StoreyHeight = 3 };
            var pieces = ReaGeometry.InteriorPlan(lv);
            var sep = pieces.Where(p => p.Kind == PieceKind.RoomSeparation).ToList();
            var walls = pieces.Where(p => p.Kind == PieceKind.RoomWall).ToList();
            Assert.Single(sep);
            Assert.Equal(6, sep[0].Seg.X1, 3);
            Assert.Single(walls);
            Assert.Equal(9, walls[0].Seg.X1, 3);
            // the home outline itself has no exterior walls here, so all four sides become home-boundary walls
            Assert.Equal(4, pieces.Count(p => p.Kind == PieceKind.UnitWall));
        }

        [Fact]
        public void Sample_levels_produce_interior_walls_without_duplicating_exterior_ones()
        {
            var h = ReaHandoffReader.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "revit-handoff-sample.json")));
            foreach (var b in h.Buildings)
                foreach (var lv in b.Levels)
                {
                    var pieces = ReaGeometry.InteriorPlan(lv);
                    if (lv.Units.Count > 1) Assert.NotEmpty(pieces);   // levels without homes (retail, parking) have no partitions
                    var ext = lv.ExteriorWalls.Select(w => new Seg(w.Start[0], w.Start[1], w.End[0], w.End[1])).ToList();
                    // no interior piece runs along an exterior wall
                    foreach (var p in pieces.Where(p => p.Kind == PieceKind.UnitWall))
                        Assert.DoesNotContain(ext, e => ReaGeometry.Subtract(p.Seg, new[] { e }, 0.6).Count == 0);
                    // pieces are not duplicated
                    var keys = pieces.Select(p => $"{Math.Round(Math.Min(p.Seg.X1, p.Seg.X2), 2)},{Math.Round(Math.Min(p.Seg.Y1, p.Seg.Y2), 2)},{Math.Round(Math.Max(p.Seg.X1, p.Seg.X2), 2)},{Math.Round(Math.Max(p.Seg.Y1, p.Seg.Y2), 2)}").ToList();
                    Assert.Equal(keys.Count, keys.Distinct().Count());
                }
        }

        [Fact]
        public void Interior_walls_run_on_to_the_exterior_wall_centreline()
        {
            var h = ReaHandoffReader.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "revit-handoff-sample.json")));
            var lv = h.Buildings[0].Levels[0];
            var ext = lv.ExteriorWalls.Select(w => new Seg(w.Start[0], w.Start[1], w.End[0], w.End[1])).ToList();
            int touching = 0;
            foreach (var p in ReaGeometry.InteriorPlan(lv))
                foreach (var (x, y) in new[] { (p.Seg.X1, p.Seg.Y1), (p.Seg.X2, p.Seg.Y2) })
                {
                    double d = ext.Min(e => ReaGeometry.DistToSeg(x, y, e.X1, e.Y1, e.X2, e.Y2));
                    Assert.False(d > 0.001 && d < 0.6, $"{p.Kind} {p.Seg} stops {d:0.000} m short of an exterior wall");
                    if (d <= 0.001) touching++;
                }
            Assert.True(touching > 4);           // party walls and partitions reach the facade
        }

        [Fact]
        public void Extension_only_reaches_walls_straight_ahead_and_close()
        {
            var walls = new List<Seg> { new Seg(0, 10, 20, 10) };
            var s = ReaGeometry.ExtendToWalls(new Seg(5, 0, 5, 9.8), walls, 0.6);
            Assert.Equal(10, s.Y2, 6);
            Assert.Equal(0, s.Y1, 6);                                       // the far end is not touched
            var far = ReaGeometry.ExtendToWalls(new Seg(5, 0, 5, 8), walls, 0.6);
            Assert.Equal(8, far.Y2, 6);                                     // 2 m away: left alone
            var beside = ReaGeometry.ExtendToWalls(new Seg(25, 0, 25, 9.8), walls, 0.6);
            Assert.Equal(9.8, beside.Y2, 6);                                // the wall is not in front of it
        }

        [Fact]
        public void Nearest_wall_hosts_a_window()
        {
            var walls = new List<ReaWall>
            {
                new ReaWall { Id = "S", Start = new[] { 0d, 0 }, End = new[] { 10d, 0 } },
                new ReaWall { Id = "E", Start = new[] { 10d, 0 }, End = new[] { 10d, 10 } },
            };
            var (i, d) = ReaGeometry.NearestWall(walls, 9.9, 5);
            Assert.Equal(1, i);
            Assert.True(d < 0.2);
        }
    }

    public class SyncKeyTests
    {
        private static ReaHandoff Sample() => ReaHandoffReader.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "revit-handoff-sample.json")));

        [Fact]
        public void Segment_key_ignores_direction_and_sub_centimetre_noise()
        {
            Assert.Equal(ReaSync.SegKey(new Seg(1, 2, 5, 2)), ReaSync.SegKey(new Seg(5, 2, 1, 2)));
            Assert.Equal(ReaSync.SegKey(new Seg(1, 2, 5, 2)), ReaSync.SegKey(new Seg(1.001, 2.002, 5, 2)));
            Assert.NotEqual(ReaSync.SegKey(new Seg(1, 2, 5, 2)), ReaSync.SegKey(new Seg(1, 2, 5.5, 2)));
        }

        [Fact]
        public void Hash_changes_only_when_a_value_REA_sent_changes()
        {
            var a = ReaSync.Hash(new Seg(0, 0, 4, 0), 3.2, "REA Exterior 350", 0.0);
            Assert.Equal(a, ReaSync.Hash(new Seg(0, 0, 4, 0), 3.2, "REA Exterior 350", 0.0));
            Assert.Equal(a, ReaSync.Hash(new Seg(0, 0, 4.0001, 0), 3.2, "REA Exterior 350", 0.0));   // < 1 mm
            Assert.NotEqual(a, ReaSync.Hash(new Seg(0, 0, 4.01, 0), 3.2, "REA Exterior 350", 0.0));
            Assert.NotEqual(a, ReaSync.Hash(new Seg(0, 0, 4, 0), 3.5, "REA Exterior 350", 0.0));
            Assert.NotEqual(a, ReaSync.Hash(new Seg(0, 0, 4, 0), 3.2, "REA Exterior 300", 0.0));
            Assert.NotEqual(ReaSync.Hash("a", null), ReaSync.Hash(null, "a"));
        }

        private static HashSet<string> WallKeys(ReaBuildingLevel lv) =>
            new HashSet<string>(ReaGeometry.InteriorPlan(lv).Select(p => p.Kind + ":" + ReaSync.SegKey(p.Seg)));

        [Fact]
        public void Changing_one_home_leaves_the_other_walls_with_the_same_ids()
        {
            var before = Sample();
            var after = Sample();
            var lv = after.Buildings[0].Levels[0];
            var unit = lv.Units[0];
            // move one internal room division of the first home by 0.5 m
            var room = unit.Rooms.First(r => r.Outline[0].Outer.Count == 4);
            double minX = room.Outline[0].Outer.Min(p => p[0]), maxX = room.Outline[0].Outer.Max(p => p[0]);
            foreach (var r in unit.Rooms) foreach (var p in r.Outline[0].Outer) if (Math.Abs(p[0] - maxX) < 1e-6 && maxX < unit.Outline[0].Outer.Max(q => q[0]) - 1e-6) p[0] -= 0.5;

            var k0 = WallKeys(before.Buildings[0].Levels[0]);
            var k1 = WallKeys(lv);
            Assert.False(k0.SetEquals(k1), "the edit should change at least one wall");
            var same = k0.Intersect(k1).Count();
            Assert.True(same >= k0.Count - 6, $"only {same} of {k0.Count} walls kept their id");
            // other levels and the other building are untouched
            for (int i = 1; i < before.Buildings[0].Levels.Count; i++)
                Assert.True(WallKeys(before.Buildings[0].Levels[i]).SetEquals(WallKeys(after.Buildings[0].Levels[i])));
            Assert.True(WallKeys(before.Buildings[1].Levels[0]).SetEquals(WallKeys(after.Buildings[1].Levels[0])));
        }

        [Fact]
        public void Same_scheme_twice_gives_identical_ids_and_hashes()
        {
            var a = Sample(); var b = Sample();
            for (int i = 0; i < a.Buildings.Count; i++)
                for (int j = 0; j < a.Buildings[i].Levels.Count; j++)
                    Assert.True(WallKeys(a.Buildings[i].Levels[j]).SetEquals(WallKeys(b.Buildings[i].Levels[j])));
        }
    }

    [Collection("ports")]
    public class LinkServerTests
    {
        private const string Origin = "https://spacio.reaspacio.duckdns.org";
        private static readonly int[] TestPorts = { 47190, 47191, 47192, 47193, 47194, 47195 };

        private static string Fixture() => File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "revit-handoff-sample.json"));

        private static async Task<HttpResponseMessage> Post(int port, string? origin, string? code, string body)
        {
            using var c = new HttpClient();
            var req = new HttpRequestMessage(HttpMethod.Post, $"http://127.0.0.1:{port}/rea/handoff") { Content = new StringContent(body, Encoding.UTF8, "application/json") };
            if (origin != null) req.Headers.Add("Origin", origin);
            if (code != null) req.Headers.Add("X-REA-Pairing-Code", code);
            return await c.SendAsync(req);
        }

        [Fact]
        public void Pairing_code_is_six_random_digits()
        {
            var codes = Enumerable.Range(0, 50).Select(_ => ReaLinkServer.NewCode()).ToList();
            Assert.All(codes, c => Assert.Matches("^[1-9][0-9]{5}$", c));
            Assert.True(codes.Distinct().Count() > 40);
        }

        [Fact]
        public async Task Accepts_the_scheme_once_with_the_right_origin_and_code()
        {
            using var s = ReaLinkServer.Start(ports: TestPorts, fixedCodeForTests: "123456");
            ReaHandoff? got = null;
            s.Received += (h, o) => got = h;
            var r = await Post(s.Port, Origin, "123456", Fixture());
            Assert.Equal(HttpStatusCode.OK, r.StatusCode);
            Assert.Equal(Origin, r.Headers.GetValues("Access-Control-Allow-Origin").Single());
            Assert.NotNull(got);
            Assert.Equal(2, got!.Buildings.Count);
            // the pairing code works once
            Assert.Equal(HttpStatusCode.Gone, (await Post(s.Port, Origin, "123456", Fixture())).StatusCode);
        }

        [Fact]
        public async Task Refuses_other_websites()
        {
            using var s = ReaLinkServer.Start(ports: TestPorts, fixedCodeForTests: "123456");
            var r = await Post(s.Port, "https://evil.example.net", "123456", Fixture());
            Assert.Equal(HttpStatusCode.Forbidden, r.StatusCode);
            Assert.False(r.Headers.Contains("Access-Control-Allow-Origin"));
            r = await Post(s.Port, null, "123456", Fixture());
            Assert.Equal(HttpStatusCode.Forbidden, r.StatusCode);
        }

        [Fact]
        public async Task Wrong_code_is_refused_and_five_wrong_codes_turn_typed_pairing_off()
        {
            using var s = ReaLinkServer.Start(ports: TestPorts, fixedCodeForTests: "123456");
            for (int i = 0; i < 5; i++)
                Assert.Equal(HttpStatusCode.Unauthorized, (await Post(s.Port, Origin, "000000", Fixture())).StatusCode);
            Assert.Equal(HttpStatusCode.Gone, (await Post(s.Port, Origin, "123456", Fixture())).StatusCode);
            var fresh = s.RenewCode();                         // "Show a code" in Revit turns it back on
            Assert.Equal(HttpStatusCode.OK, (await Post(s.Port, Origin, fresh, Fixture())).StatusCode);
        }

        [Fact]
        public async Task Bad_scheme_is_refused_with_the_reason()
        {
            using var s = ReaLinkServer.Start(ports: TestPorts, fixedCodeForTests: "123456");
            var r = await Post(s.Port, Origin, "123456", "{\"schema\":\"nope\"}");
            Assert.Equal((HttpStatusCode)422, r.StatusCode);
            Assert.Contains("not a REA Spacio", await r.Content.ReadAsStringAsync());
        }

        [Fact]
        public async Task Preflight_allows_the_private_network_request_for_REA_only()
        {
            using var s = ReaLinkServer.Start(ports: TestPorts, fixedCodeForTests: "123456");
            using var c = new HttpClient();
            var ok = new HttpRequestMessage(HttpMethod.Options, $"http://127.0.0.1:{s.Port}/rea/handoff");
            ok.Headers.Add("Origin", Origin);
            ok.Headers.Add("Access-Control-Request-Private-Network", "true");
            var r = await c.SendAsync(ok);
            Assert.Equal(HttpStatusCode.NoContent, r.StatusCode);
            Assert.Equal("true", r.Headers.GetValues("Access-Control-Allow-Private-Network").Single());
            var bad = new HttpRequestMessage(HttpMethod.Options, $"http://127.0.0.1:{s.Port}/rea/handoff");
            bad.Headers.Add("Origin", "https://evil.example.net");
            Assert.Equal(HttpStatusCode.Forbidden, (await c.SendAsync(bad)).StatusCode);
        }

        [Fact]
        public async Task Expired_code_is_refused()
        {
            using var s = ReaLinkServer.Start(ports: TestPorts, lifetime: TimeSpan.FromMilliseconds(300), fixedCodeForTests: "123456");
            await Task.Delay(800);
            var sw = System.Diagnostics.Stopwatch.StartNew();
            var r = await Post(s.Port, Origin, "123456", Fixture());
            Assert.Equal(HttpStatusCode.Gone, r.StatusCode);
            Assert.True(sw.Elapsed < TimeSpan.FromSeconds(5), $"took {sw.Elapsed}");
            Assert.False(s.IsPaired);
        }

        private static async Task<HttpResponseMessage> Send(HttpMethod m, int port, string path, string? origin, string? session, string? body = null)
        {
            using var c = new HttpClient();
            var req = new HttpRequestMessage(m, $"http://127.0.0.1:{port}{path}");
            if (body != null) req.Content = new StringContent(body, Encoding.UTF8, "application/json");
            if (origin != null) req.Headers.Add("Origin", origin);
            if (session != null) req.Headers.Add("X-REA-Session", session);
            return await c.SendAsync(req);
        }

        [Fact]
        public async Task Live_session_accepts_later_versions_without_the_code()
        {
            using var s = ReaLinkServer.Start(ports: TestPorts, fixedCodeForTests: "123456");
            var got = new List<ReaHandoff>();
            s.Received += (h, o) => { lock (got) got.Add(h); };
            s.StatusJson = () => "{\"ok\":true,\"applied\":7}";
            var first = await Post(s.Port, Origin, "123456", Fixture());
            var session = (string)JObject.Parse(await first.Content.ReadAsStringAsync())["session"]!;
            Assert.Matches("^[0-9a-f]{64}$", session);
            Assert.True(s.IsPaired);

            var j = JObject.Parse(Fixture());
            j["project"]!["alternative_name"] = "Scheme B";
            for (int i = 0; i < 3; i++)
                Assert.Equal(HttpStatusCode.Accepted, (await Send(HttpMethod.Post, s.Port, "/rea/handoff", Origin, session, j.ToString())).StatusCode);
            Assert.Equal(4, got.Count);
            Assert.Equal("Scheme B", got[3].Project.AlternativeName);
            Assert.Equal(4, s.ReceivedCount);

            var st = await Send(HttpMethod.Get, s.Port, "/rea/status", Origin, session);
            Assert.Equal(HttpStatusCode.OK, st.StatusCode);
            Assert.Equal(7, (int)JObject.Parse(await st.Content.ReadAsStringAsync())["applied"]!);
            var ping = JObject.Parse(await (await Send(HttpMethod.Get, s.Port, "/rea/ping", Origin, null)).Content.ReadAsStringAsync());
            Assert.False((bool)ping["needs_code"]!);
        }

        [Fact]
        public async Task Live_session_refuses_a_wrong_key_other_sites_and_bad_versions()
        {
            using var s = ReaLinkServer.Start(origins: new[] { Origin, "http://127.0.0.1:8777" }, ports: TestPorts, fixedCodeForTests: "123456");
            int n = 0; s.Received += (h, o) => Interlocked.Increment(ref n);
            var first = await Post(s.Port, Origin, "123456", Fixture());
            var session = (string)JObject.Parse(await first.Content.ReadAsStringAsync())["session"]!;
            Assert.Equal(HttpStatusCode.Unauthorized, (await Send(HttpMethod.Post, s.Port, "/rea/handoff", Origin, new string('0', 64), Fixture())).StatusCode);
            // an allowed origin, but not the page that paired
            Assert.Equal(HttpStatusCode.Unauthorized, (await Send(HttpMethod.Post, s.Port, "/rea/handoff", "http://127.0.0.1:8777", session, Fixture())).StatusCode);
            Assert.Equal(HttpStatusCode.Forbidden, (await Send(HttpMethod.Post, s.Port, "/rea/handoff", "https://evil.example.net", session, Fixture())).StatusCode);
            Assert.Equal((HttpStatusCode)422, (await Send(HttpMethod.Post, s.Port, "/rea/handoff", Origin, session, "{\"schema\":\"x\"}")).StatusCode);
            Assert.Equal(HttpStatusCode.Unauthorized, (await Send(HttpMethod.Get, s.Port, "/rea/status", Origin, null)).StatusCode);
            Assert.Equal(1, n);                                     // only the paired first version got through
        }

        [Fact]
        public async Task Stopping_the_link_ends_the_session()
        {
            var s = ReaLinkServer.Start(ports: TestPorts, fixedCodeForTests: "123456");
            var first = await Post(s.Port, Origin, "123456", Fixture());
            var session = (string)JObject.Parse(await first.Content.ReadAsStringAsync())["session"]!;
            s.Stop();
            await Task.Delay(200);
            await Assert.ThrowsAnyAsync<HttpRequestException>(() => Send(HttpMethod.Post, s.Port, "/rea/handoff", Origin, session, Fixture()));
        }

        [Fact]
        public void Listens_on_loopback_only()
        {
            using var s = ReaLinkServer.Start(ports: TestPorts, fixedCodeForTests: "123456");
            var props = System.Net.NetworkInformation.IPGlobalProperties.GetIPGlobalProperties();
            var mine = props.GetActiveTcpListeners().Where(e => e.Port == s.Port).ToList();
            Assert.NotEmpty(mine);
            Assert.All(mine, e => Assert.True(IPAddress.IsLoopback(e.Address)));
        }
    }
}
