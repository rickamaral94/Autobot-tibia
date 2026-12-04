package com.amaral.autobotalbion.core;

import java.util.List;
import java.util.function.IntBinaryOperator;
import java.util.regex.*;

/** Fractions are HP evidence only inside the upper-left red/blue HUD bands. */
public final class HudHealth {
    public record Line(String text,int left,int top,int right,int bottom) {}
    public record Reading(int current,int maximum,int left,int top,int right,int bottom,double red,double blue) {
        public double percent(){return 100d*current/maximum;}
    }
    private static final Pattern FRACTION=Pattern.compile("^([0-9]{1,7})\\s*[/|]\\s*([0-9]{1,7})$");
    private HudHealth() {}
    public static Reading read(List<Line> lines,int width,int height,IntBinaryOperator pixel){
        if(width<=0 || height<=0)return null;
        Reading found=null;
        for(Line line:lines){
            int w=line.right-line.left,h=line.bottom-line.top;
            if(w<=0 || h<3 || line.left<0 || line.top<0 || line.right>width*.35 || line.bottom>height*.18 || h>height*.05 || w<h*2)continue;
            Matcher m=FRACTION.matcher(line.text.trim());if(!m.matches())continue;
            int current=Integer.parseInt(m.group(1)),maximum=Integer.parseInt(m.group(2));
            if(maximum<=0 || current>maximum)continue;
            int left=Math.max(0,line.left-h*2),right=Math.min(width,line.right+h*2);
            double red=ratio(pixel,left,Math.max(0,line.top-h/3),right,Math.min(height,line.bottom+h/5),true);
            double blue=ratio(pixel,left,line.bottom,right,Math.min(height,line.bottom+h*2),false);
            if(red<.12 || blue<.12)continue;
            Reading candidate=new Reading(current,maximum,line.left,line.top,line.right,line.bottom,red,blue);
            if(found!=null && (found.current!=current || found.maximum!=maximum))return null;
            found=candidate;
        }
        return found;
    }
    private static double ratio(IntBinaryOperator pixel,int left,int top,int right,int bottom,boolean red){
        int count=0,total=0;
        for(int y=top;y<bottom;y++)for(int x=left;x<right;x++){
            int p=pixel.applyAsInt(x,y),r=(p>>16)&255,g=(p>>8)&255,b=p&255;
            if(red?r>80 && r>g*1.25 && r>b*1.25:b>60 && b>r*1.2 && b>g*1.03)count++;
            total++;
        }
        return total==0?0:(double)count/total;
    }
}
