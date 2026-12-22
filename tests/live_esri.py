"""Optional, explicitly invoked online check using a public urban test extent only."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from parcel_atlas import ParcelAtlas
from parcel_atlas.background import make_base
from pyproj import Transformer
from math import floor


def main():
    x,y=Transformer.from_crs(4326,3857,always_xy=True).transform(-73.981,40.76)
    x,y=floor(x),floor(y)
    pieces=[dict(file=f"sheet1_0_{i}",i=i,j=0,w=404,h=404,
                 bbox=[x+i*384-10,y-394,x+(i+1)*384+10,y+10]) for i in range(2)]
    grid=dict(w=768,h=384,dx=384,dy=384,pad=10,nx=2,ny=1,specs=pieces)
    job=ParcelAtlas(source="unused",background="esri",output_dir="unused")
    im,seams=make_base(job,grid)
    with im:
        if im.size!=(768,384) or not any(s[0]=="sheet1_0_1_W" for s in seams):
            raise RuntimeError("意外的拼图尺寸或缺少接缝")
        print("Esri World Imagery", im.size, seams)


if __name__=="__main__":
    main()
