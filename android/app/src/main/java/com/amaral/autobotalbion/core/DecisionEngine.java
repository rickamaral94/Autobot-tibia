package com.amaral.autobotalbion.core;

/** Plano independente de cliques. Evidência desconhecida continua desconhecida. */
public final class DecisionEngine {
    public static final int RETURN_LOAD_PERCENT = 85;
    public enum Goal { ASSESS, RECOVER, SELL, GATHER, HUNT, PREPARE }
    public record State(Double health, Double load, Boolean mounted, boolean inventoryComplete,
                        boolean woodTool, boolean gatherSet, boolean combatSet, boolean rawMaterials) {}
    public record Plan(Goal goal, String reason, boolean ready) {}
    private Goal retained = Goal.ASSESS;
    public synchronized Plan decide(State s) {
        if (s.health() == null) return new Plan(Goal.ASSESS,s.load()==null?"Ler vida e carga antes de agir.":"Vida ainda não reconhecida no HUD.",false);
        if (s.health() < 45) { retained=Goal.RECOVER;return new Plan(retained,"Priorizar recuperação da vida.",false); }
        if (s.load() == null) return new Plan(Goal.ASSESS,"Carga ainda não reconhecida; abra o inventário para registrar essa tela.",false);
        if (s.load() >= RETURN_LOAD_PERCENT || retained==Goal.SELL && (!s.inventoryComplete() || s.rawMaterials())) {
            retained=Goal.SELL;return new Plan(retained,"Priorizar cidade e venda de matérias-primas; preservar equipamento, ferramentas e montaria.",false);
        }
        if (!s.inventoryComplete()) return new Plan(Goal.ASSESS,"Inspecionar a mochila e os equipamentos.",false);
        if (s.woodTool() && s.gatherSet()) { retained=Goal.GATHER;return new Plan(retained,"Ferramenta e conjunto próprios conferidos.",true); }
        if (s.combatSet()) { retained=Goal.HUNT;return new Plan(retained,"Conjunto próprio de combate conferido.",true); }
        retained=Goal.PREPARE;return new Plan(retained,"Faltam equipamento/ferramenta próprios confirmados. Não comprar automaticamente.",false);
    }
}
