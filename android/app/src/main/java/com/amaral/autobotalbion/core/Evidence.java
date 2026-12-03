package com.amaral.autobotalbion.core;

import java.util.regex.*;
import java.text.Normalizer;
import java.util.Locale;
public final class Evidence {
    public static String normal(String value) { return Normalizer.normalize(value,Normalizer.Form.NFKD).replaceAll("\\p{M}","").toLowerCase(Locale.ROOT).trim(); }
    public static boolean diagnosticConfirmation(String text) {
        for(String line:text.split("\\n"))if(normal(line).matches("toque\\s+confirmad[o0]"))return true;
        return false;
    }
    public static Double labeledPercent(String text,String labels) {
        Matcher m=Pattern.compile("(?:"+labels+")[^0-9]{0,16}([0-9]{1,4}(?:[.,][0-9]{1,2})?)\\s*%",Pattern.CASE_INSENSITIVE).matcher(normal(text));
        Double value=null;
        while(m.find()) { double x=Double.parseDouble(m.group(1).replace(',','.'));if(x>10000)continue;value=value==null?x:Math.max(value,x); }
        return value;
    }
    public static Double labeledHealth(String text) {
        Matcher m=Pattern.compile("(?:vida|health|hp)[^0-9]{0,12}([0-9]{1,7})\\s*/\\s*([0-9]{1,7})").matcher(normal(text));
        if(!m.find())return null;
        double current=Double.parseDouble(m.group(1)),max=Double.parseDouble(m.group(2));
        return max>0 && current<=max?100*current/max:null;
    }
}
