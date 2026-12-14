import { useEffect, useState } from "react";
import { fetchGlpiStatus } from "../../api/glpi";
import { useAuth } from "../../contexts/AuthContext";

// true quando a integração com o GLPI está configurada e o usuário é da equipe da plataforma (o servidor responde
// 403 aos demais). A resposta fica guardada por usuário: o painel pergunta uma vez por sessão.
const cache = new Map<string, Promise<boolean>>();

export function useGlpiAtivo(): boolean {
  const { me } = useAuth();
  const chave = me ? `${me.usuario.id ?? "admin"}:${me.conta?.id ?? ""}` : "";
  const [ativo, setAtivo] = useState(false);

  useEffect(() => {
    if (!chave) return;
    let vivo = true;
    let p = cache.get(chave);
    if (!p) {
      p = fetchGlpiStatus().then((s) => s.configurado).catch(() => false);
      cache.set(chave, p);
    }
    p.then((v) => { if (vivo) setAtivo(v); });
    return () => { vivo = false; };
  }, [chave]);

  return ativo;
}
