"""Offline regression checks. No changes to external imagery or existing jobs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import json
import subprocess
import sys
import unittest

from geo import dispatch
import rasterio as rio
from rasterio.transform import from_origin
import numpy as np

class Check(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.first = self.raster("前期",30)
        self.last = self.raster("后期",70)
        self.job = dict(rasters=[self.first,self.last],mode="ndvi",difference=True,formats=[],
                        output_dir=str(self.root/"地块结果"))

    def raster(self,name,nir,x0=300000):
        path=self.root/(name+".tif")
        with rio.open(path,"w",driver="GTiff",dtype="uint16",count=4,width=16,height=12,
                      crs="EPSG:32651",transform=from_origin(x0,5400000,10,10),nodata=65535) as ds:
            a=np.ones((4,12,16),dtype=np.uint16)
            a[1]=20
            a[2]=10
            a[3]=nir
            a[:,0,0]=65535
            a[:,0,1]=0
            ds.write(a)
            ds.descriptions=("Blue","Green","Red","Near infrared")
            ds.scales=(.01,)*4
        return str(path)

    def test_ndvi_delta_scale(self):
        a=dispatch("raster",self.job)
        self.assertEqual(a["status"],"ok",str(a))
        for row,expected in zip(a["summary"],[.5,.75,.25],strict=True):
            self.assertEqual(row["valid_pixels"],190)
            self.assertAlmostEqual(row["mean"],expected,6)
        self.assertEqual(dispatch("raster",self.job)["error"],"FileExistsError")
        a=dispatch("raster",dict(self.job,mode="band",bands=[4],output_dir=str(self.root/"band")))
        self.assertAlmostEqual(a["summary"][2]["maximum"],.4,6)

    def test_band_safety(self):
        for args in ({"mode":"mndwi"},{"mode":"ndci"},{"bands":[3,4]},{"bands":[8,4]}):
            self.assertEqual(dispatch("raster",dict(self.job,**args))["field"],"bands")
        self.assertFalse(Path(self.job["output_dir"]).exists())

    def test_alignment_and_common_coverage(self):
        job=dict(self.job,rasters=[self.first,self.raster("另一网格",70,300050)])
        self.assertEqual(dispatch("raster",job)["field"],"align")
        a=dispatch("raster",dict(job,align=True))
        self.assertEqual(a["status"],"ok",str(a))
        self.assertEqual(a["summary"][2]["valid_pixels"],11*12-2)
        self.assertAlmostEqual(a["summary"][2]["mean"],.25,6)

    def test_sample_csv(self):
        p=self.root/"stations.csv"
        p.write_text("id,x,y\n1,300085,5399945\n2,300005,5399995\n3,300500,5399995\n",encoding="utf-8-sig")
        j=dict(rasters=[self.first],points=str(p),x_field="x",y_field="y",id_field="id",bands=[4],output_dir=self.job["output_dir"])
        self.assertEqual(dispatch("sample",j)["field"],"points_crs")
        a=dispatch("sample",dict(j,points_crs="EPSG:32651"))
        self.assertEqual(a["sample_status"],{"ok":1,"nodata":1,"outside":1})
        self.assertAlmostEqual(a["summary"][0]["mean"],.3)

    def test_vector_holes_and_cli_batch(self):
        geom={"type":"Polygon","coordinates":[[[124,49],[124.01,49],[124.01,49.01],[124,49.01],[124,49]],
               [[124.002,49.002],[124.002,49.004],[124.004,49.004],[124.004,49.002],[124.002,49.002]]]}
        src=self.root/"地块.geojson"
        src.write_text(json.dumps({"type":"FeatureCollection","features":[{"type":"Feature","geometry":geom,"properties":{"id":"A"}}]}))
        dst=self.root/"矢量"
        job=[dict(self.job,action="raster"),dict(action="vector",source=str(src),label_field="id",target_crs="EPSG:32651",
             output_dir=str(dst),formats=[])]
        cfg=self.root/"job.json"
        cfg.write_text(json.dumps(job,ensure_ascii=False),encoding="utf-8-sig")
        ret=subprocess.run([sys.executable,"-B","-X","utf8",str(Path(__file__).with_name("geo.py")),"run",str(cfg)],
                           stdout=subprocess.PIPE,encoding="utf-8")
        self.assertEqual(ret.returncode,0,ret.stdout)
        self.assertEqual(len(json.loads(ret.stdout)["results"]),2)
        with open(dst/"vertices.csv",encoding="utf-8-sig") as f:
            self.assertEqual([r["ring"] for r in csv.DictReader(f)],["0"]*4+["1"]*4)

if __name__=="__main__":
    unittest.main()
