package com.amaral.autobotalbion.core;
import java.util.List;
import java.util.regex.*;
public final class InventoryEvidence {
    public record Reading(Double current,Double secondary,String source) {
        public Double effective(){return current==null?null:secondary==null?current:Math.max(current,secondary);}
    }
    private static final String NUMBER="([0-9]{1,4}(?:[.,][0-9]{1,2})?)";
    private static final Pattern PAIR=Pattern.compile("(?<![0-9A-Za-z])"+NUMBER+"\\s*%[^0-9%]{0,12}\\([^0-9%]{0,12}"+NUMBER+"\\s*%\\s*\\)");
    private static final Pattern SINGLE=Pattern.compile("(?<![0-9A-Za-z])"+NUMBER+"\\s*%");
    private InventoryEvidence() {}
    public static Reading read(List<HudHealth.Line> lines,int width,int height){
        boolean title=false,sort=false,stack=false;
        for(HudHealth.Line line:lines){
            if(line.left()<width*.62 || line.right()>width || line.top()<0 || line.bottom()>height)continue;
            String text=Evidence.normal(line.text());
            if(line.bottom()<height*.25 && text.matches(".*\\b(inventario|inventory)\\b.*"))title=true;
            if(line.top()>height*.75){sort|=text.matches(".*\\b(classificar|sort)\\b.*");stack|=text.matches(".*\\b(empilhar|stack)\\b.*");}
        }
        if(!title || !sort || !stack)return null;
        Reading found=null;
        for(HudHealth.Line line:lines){
            double cy=(line.top()+line.bottom())/2d;
            if(line.left()<width*.65 || line.right()>width || cy<height*.35 || cy>height*.72)continue;
            String text=line.text();Matcher pair=PAIR.matcher(text);Reading candidate=null;
            if(pair.find()){
                int percents=0;for(int i=0;i<text.length();i++)if(text.charAt(i)=='%')percents++;
                if(percents!=2)continue;candidate=new Reading(value(pair.group(1)),value(pair.group(2)),text);
            }
            else if(!text.contains("(") && !text.contains(")")){
                Matcher single=SINGLE.matcher(text);
                if(single.find()){Double first=value(single.group(1));if(!single.find())candidate=new Reading(first,null,text);}
            }
            if(candidate==null || candidate.current==null || candidate.secondary!=null && candidate.secondary>10000)continue;
            if(found!=null && (!found.current.equals(candidate.current) || !java.util.Objects.equals(found.secondary,candidate.secondary)))return new Reading(null,null,"ambiguous_percentages");
            found=candidate;
        }
        return found==null?new Reading(null,null,"weight_not_read"):found;
    }
    private static Double value(String n){double d=Double.parseDouble(n.replace(',','.'));return d<=10000?d:null;}
}
