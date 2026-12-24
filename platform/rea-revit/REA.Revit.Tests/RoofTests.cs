using Newtonsoft.Json.Linq;
using REA.Revit;
using Xunit;

namespace ReaTests
{
    public class RoofTests
    {
        private static string Fixture(string name = "revit-handoff-roofs.json") => File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", name));

        [Fact]
        public void Reads_roofs_and_facade_system_written_by_REA_Spacio()
        {
            var h = ReaHandoffReader.Parse(Fixture());
            Assert.Equal(new[] { "hip", "gable", "shed", "mansard" }, h.Buildings.Select(b => b.Roof!.Kind).ToArray());
            Assert.Equal("Villa, contemporary", h.Buildings[0].FacadeSystem);
            Assert.Equal("", h.Buildings[1].FacadeSystem);
            Assert.Equal(2, h.Buildings[0].Roof!.Skylights.Count);
            Assert.Equal(4, ReaHandoffReader.Summarise(h).Roofs);
            Assert.Contains("4 shaped roof(s)", ReaHandoffReader.Summarise(h).ToString());
        }

        [Fact]
        public void Hip_gable_and_one_slope_use_a_footprint_with_the_right_sloping_edges()
        {
            var b = ReaHandoffReader.Parse(Fixture()).Buildings;
            Assert.Equal(new[] { true, true, true, false }, b.Select(x => ReaRoofRules.UsesFootprint(x.Roof!)).ToArray());
            Assert.Equal(4, b[0].Roof!.Footprint[0].Edges().Count(e => e.slopes));
            Assert.Equal(2, b[1].Roof!.Footprint[0].Edges().Count(e => e.slopes));
            Assert.Single(b[2].Roof!.Footprint[0].Edges(), e => e.slopes);
            var hip = b[0].Roof!;
            Assert.True(hip.EavesElevation < hip.TopOfWalls);                      // the eaves hang below the wall top
            // a hip over a 9 m wide block at 30 degrees: the ridge is where the slopes of the footprint meet
            double ridge = hip.EavesElevation + (9 + 2 * hip.Eaves) / 2 * ReaRoofRules.SlopeRatio(hip.Slope);
            Assert.Equal(ridge, hip.Highest, 2);
            Assert.True(ReaRoofRules.HeightMatches(hip, ridge + 0.2));
            Assert.False(ReaRoofRules.HeightMatches(hip, ridge + 3));              // a slope Revit read in another unit is refused
        }

        [Fact]
        public void Faces_are_cut_into_triangles()
        {
            var face = new List<double[]> { new[] { 0d, 0, 0 }, new[] { 4d, 0, 0 }, new[] { 3d, 2, 1 }, new[] { 1d, 2, 1 } };
            Assert.Equal(2, ReaRoofRules.Triangles(face).Count());
        }

        [Theory]
        [InlineData("\"a string\"")]
        [InlineData("{\"kind\":\"dome\"}")]
        [InlineData("{\"kind\":\"hip\",\"slope_deg\":\"steep\"}")]
        [InlineData("{\"kind\":\"hip\",\"slope_deg\":30,\"faces\":[]}")]
        [InlineData("{\"kind\":\"hip\",\"slope_deg\":30,\"top_of_walls_m\":6,\"eaves_elevation_m\":6,\"faces\":[{\"points\":[[0,0,1e12],[1,0,0],[0,1,0]]}]}")]
        public void A_bad_roof_is_left_out_and_never_stops_the_import(string roof)
        {
            var j = JObject.Parse(Fixture());
            j["buildings"]![0]!["roof"] = JToken.Parse(roof);
            j["buildings"]![0]!["facade_system"] = 7;
            var h = ReaHandoffReader.Parse(j.ToString());
            Assert.Null(h.Buildings[0].Roof);
            Assert.NotEqual("", h.Buildings[0].RoofProblem);
            Assert.Equal("", h.Buildings[0].FacadeSystem);
            Assert.NotNull(h.Buildings[1].Roof);
        }

        [Fact]
        public void Files_without_roofs_read_as_before()
        {
            var h = ReaHandoffReader.Parse(Fixture("revit-handoff-sample.json"));
            Assert.All(h.Buildings, b => { Assert.Null(b.Roof); Assert.Equal("", b.RoofProblem); Assert.Equal("", b.FacadeSystem); });
            Assert.DoesNotContain("roof", ReaHandoffReader.Summarise(h).ToString());
        }
    }
}
