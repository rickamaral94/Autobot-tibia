package com.amaral.autobotalbion.core;
import java.util.*;
import org.junit.Test;
import static org.junit.Assert.*;
public final class InventoryEvidenceTest {
    private List<HudHealth.Line> panel(String cargo){return new ArrayList<>(List.of(new HudHealth.Line("Inventário 835",950,50,1150,75),new HudHealth.Line("Classificar",1010,650,1120,675),new HudHealth.Line("Empilhar",1140,650,1230,675),new HudHealth.Line(cargo,1000,400,1190,430)));}
    @Test public void preservesBothPercentagesAndPlansConservatively(){var r=InventoryEvidence.read(panel("i 7% ( 243%)"),1280,720);assertNotNull(r);assertEquals(7,r.current(),.001);assertEquals(243,r.secondary(),.001);assertEquals(243,r.effective(),.001);}
    @Test public void chatIsNotInventory(){assertNull(InventoryEvidence.read(List.of(new HudHealth.Line("Inventário 7% (243%)",30,500,400,530)),1280,720));}
    @Test public void missingPanelAnchorsAreRejected(){var l=panel("7% (243%)");l.remove(2);assertNull(InventoryEvidence.read(l,1280,720));}
    @Test public void itemPercentagesOutsideWeightRowAreIgnored(){var l=panel("7% (243%)");l.add(new HudHealth.Line("99%",1000,560,1100,580));assertEquals(243,InventoryEvidence.read(l,1280,720).effective(),.001);}
    @Test public void incompleteParenthesisRemainsUnknown(){assertNull(InventoryEvidence.read(panel("7% (??)"),1280,720).effective());}
    @Test public void conflictingWeightRowsRemainUnknown(){var l=panel("7% (243%)");l.add(new HudHealth.Line("8% (240%)",1000,440,1190,460));assertNull(InventoryEvidence.read(l,1280,720).effective());}
}
