package com.amaral.autobotalbion.core;
import java.util.List;
import java.util.function.IntBinaryOperator;
import org.junit.Test;
import static org.junit.Assert.*;
public final class HudHealthTest {
    private final IntBinaryOperator bands=(x,y)->x>=90 && x<400 && y>=40 && y<57?0xffce4535:x>=90 && x<400 && y>=57 && y<80?0xff2879c8:0xff101010;
    private HudHealth.Line line(String text){return new HudHealth.Line(text,120,43,200,55);}
    @Test public void pipeFractionNeedsSpatialAndColorEvidence(){HudHealth.Reading r=HudHealth.read(List.of(line("2227|2227")),1280,720,bands);assertNotNull(r);assertEquals(2227,r.current());assertEquals(100,r.percent(),.001);}
    @Test public void fractionOutsideHudIsNotHealth(){assertNull(HudHealth.read(List.of(new HudHealth.Line("2227/2227",120,500,200,512)),1280,720,bands));}
    @Test public void bareFractionsAndManaAreRejected(){assertNull(HudHealth.read(List.of(line("241/241")),1280,720,(x,y)->0xff2879c8));assertNull(HudHealth.read(List.of(line("2227/2227")),1280,720,(x,y)->0xff101010));}
    @Test public void invalidAndNonLiteralValuesStayUnknown(){for(String bad:List.of("241|24","2227/0","2O/100","2227/2227 gold"))assertNull(HudHealth.read(List.of(line(bad)),1280,720,bands));}
    @Test public void conflictingHudCandidatesAreRejected(){assertNull(HudHealth.read(List.of(line("2227/2227"),new HudHealth.Line("400/500",260,43,330,55)),1280,720,bands));}
}
