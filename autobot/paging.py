"""Mescla páginas sobrepostas sem transformar rolagem em duplicação de estoque."""
class PageOverlapError(ValueError):pass

class BagPages:
    def __init__(self):self.rows=[]
    def append(self,rows):
        if not self.rows:self.rows=list(rows);return 0
        matches=[k for k in range(1,min(len(rows),len(self.rows))+1) if self.rows[-k:]==rows[:k]]
        if not matches:raise PageOverlapError('Rolagem sem sobreposição reconhecida; estoque não será somado.')
        if len(matches)>1 and any(any(cell is not None for cell in row) for row in rows[:max(matches)]):
            raise PageOverlapError('Linhas repetidas tornam a posição ambígua; não duplicar itens.')
        overlap=max(matches);offset=len(self.rows)-overlap;self.rows.extend(rows[overlap:]);return offset
