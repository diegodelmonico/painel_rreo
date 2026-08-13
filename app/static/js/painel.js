document.addEventListener("DOMContentLoaded", () => {
    const painel = document.getElementById("painel-bi");
    if (!painel) return;

    let visao = painel.dataset.visao;
    const escopo = painel.dataset.escopo;
    const municipal = escopo === "municipio";
    const contaSelect = document.getElementById("conta");
    const colunaSelect = document.getElementById("coluna");
    const municipioSelect = document.getElementById("municipio");
    const ufSelect = document.getElementById("uf");
    const tipoSelect = document.getElementById("tipo");
    const periodicidadeSelect = document.getElementById("periodicidade");
    const anoInicialInput = document.getElementById("ano-inicial");
    const anoFinalInput = document.getElementById("ano-final");
    const bimestreInicialSelect = document.getElementById("bimestre-inicial");
    const bimestreFinalSelect = document.getElementById("bimestre-final");
    const formulario = document.getElementById("filtros-painel");
    const consultarButton = document.getElementById("consultar");
    const baixarButton = document.getElementById("baixar");
    const erroArea = document.getElementById("mensagem-erro");
    const carregandoArea = document.getElementById("estado-carregando");
    const resultadoArea = document.getElementById("resultado-area");
    let ultimaConsulta = null;

    const titulos = {receitas: "Receitas Orçamentárias", despesas: "Despesas Orçamentárias", funcao: "Despesas por Função"};
    const preferenciaColuna = {
        receitas: ["previsao atualizada"],
        despesas: ["dotacao atualizada"],
        funcao: ["dotacao atualizada", "despesas liquidadas ate o bimestre"],
    };
    const preferenciaConta = {receitas: "ReceitasCorrentes", despesas: "DespesasCorrentes"};

    const normalizar = texto => (texto || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    function mostrarErro(mensagem) { erroArea.textContent = mensagem; erroArea.hidden = false; }
    function limparErro() { erroArea.textContent = ""; erroArea.hidden = true; }
    async function obterJson(url, opcoes = {}) {
        const resposta = await fetch(url, opcoes);
        const dados = await resposta.json();
        if (!resposta.ok || !dados.sucesso) throw new Error(dados.erro || "Não foi possível consultar a base local.");
        return dados;
    }

    function preencherSelect(select, itens, valor, rotulo, vazio, preferido = null) {
        const anterior = select.value;
        select.innerHTML = "";
        if (!itens.length) {
            select.appendChild(new Option(vazio, "")); select.disabled = true; return;
        }
        for (const item of itens) select.appendChild(new Option(rotulo(item), valor(item)));
        select.disabled = false;
        if (itens.some(item => String(valor(item)) === anterior)) select.value = anterior;
        else if (preferido !== null && itens.some(item => String(valor(item)) === String(preferido))) select.value = preferido;
    }

    async function carregarUfs() {
        if (!municipal) return;
        const dados = await obterJson("/api/painel/ufs");
        preencherSelect(ufSelect, dados.ufs, item => item, item => item, "Sem UFs");
        if (dados.ufs.includes("SP")) ufSelect.value = "SP";
        await carregarMunicipios();
    }

    async function carregarMunicipios() {
        if (!municipal) return;
        const dados = await obterJson(`/api/painel/municipios?uf=${encodeURIComponent(ufSelect.value)}`);
        preencherSelect(
            municipioSelect,
            dados.municipios,
            item => item.codigo_ibge,
            item => item.nome,
            "Nenhum município disponível",
            ufSelect.value === "SP" ? 3550308 : null,
        );
    }

    async function carregarContas() {
        if (municipal) return;
        contaSelect.disabled = true; contaSelect.innerHTML = '<option>Carregando contas...</option>';
        const dados = await obterJson(`/api/painel/contas?${new URLSearchParams({visao, tipo: tipoSelect.value})}`);
        preencherSelect(contaSelect, dados.contas, item => item.codigo, item => item.rotulo_hierarquico || item.rotulo || item.conta, "Nenhuma conta disponível", preferenciaConta[visao]);
    }

    async function carregarColunas() {
        colunaSelect.disabled = true; colunaSelect.innerHTML = '<option>Carregando colunas...</option>';
        const parametros = new URLSearchParams({visao, tipo: tipoSelect.value});
        if (!municipal && contaSelect.value) parametros.set("codigo_conta", contaSelect.value);
        const dados = await obterJson(`/api/painel/colunas?${parametros}`);
        const preferida = dados.colunas.find(item => preferenciaColuna[visao].some(termo => normalizar(item.nome).includes(termo)));
        preencherSelect(colunaSelect, dados.colunas, item => item.id, item => item.nome, "Nenhuma coluna disponível", preferida?.id);
        await atualizarLimites();
    }

    async function atualizarLimites() {
        if (!colunaSelect.value) return;
        const parametros = new URLSearchParams({visao, tipo: tipoSelect.value, coluna_id: colunaSelect.value});
        if (!municipal && contaSelect.value) parametros.set("codigo_conta", contaSelect.value);
        const dados = await obterJson(`/api/painel/limites?${parametros}`);
        if (dados.ano_inicial === null) return;
        const finalAnual = Number(dados.ano_anual_final ?? dados.ano_final);
        const inicioAnual = Math.max(Number(dados.ano_anual_inicial ?? dados.ano_inicial), finalAnual - 5);
        anoInicialInput.value = inicioAnual;
        anoFinalInput.value = finalAnual;
        preencherPeriodosBimestrais(dados.ano_inicial, dados.ano_final);
    }

    function preencherPeriodosBimestrais(inicio, fim) {
        const periodos = [];
        for (let ano = Number(inicio); ano <= Number(fim); ano += 1)
            for (let bim = 1; bim <= 6; bim += 1) periodos.push({valor: `${ano}-${bim}`, rotulo: `${bim}º bim de ${ano}`});
        preencherSelect(bimestreInicialSelect, periodos, item => item.valor, item => item.rotulo, "Sem períodos");
        preencherSelect(bimestreFinalSelect, periodos, item => item.valor, item => item.rotulo, "Sem períodos");
        if (periodos.length) { bimestreInicialSelect.value = periodos[0].valor; bimestreFinalSelect.value = periodos[periodos.length - 1].valor; }
    }

    function alternarPeriodicidade() {
        const bimestral = periodicidadeSelect.value === "bimestral";
        document.getElementById("campo-ano-inicial").hidden = bimestral;
        document.getElementById("campo-ano-final").hidden = bimestral;
        document.getElementById("campo-bimestre-inicial").hidden = !bimestral;
        document.getElementById("campo-bimestre-final").hidden = !bimestral;
    }
    function formatarValor(valor) { return Number(valor).toLocaleString("pt-BR", {minimumFractionDigits: 2, maximumFractionDigits: 2}); }
    const qualidade = {
        sem_movimento_provavel: ["Sem movimento", "quality-no-movement"], conta_esperada_ausente: ["Conta ausente", "quality-warning"],
        demonstrativo_nao_encontrado: ["Não publicado", "quality-missing"], possivel_falha_coleta: ["Falha suspeita", "quality-danger"],
        falha_coleta_confirmada: ["Falha confirmada", "quality-danger"], arquivo_nao_coletado: ["Não coletado", "quality-danger"],
        valor_nao_informado: ["Sem valor", "quality-warning"], fora_vigencia_taxonomica: ["N/A", "quality-na"],
    };
    function renderizarResumo(dados) {
        const area = document.getElementById("qualidade-resumo"), c = dados.qualidade?.contagens || {};
        const partes = [["Com valor", (c.informado || 0) + (c.zero_publicado || 0)], ["Sem movimento provável", c.sem_movimento_provavel || 0], ["Não publicados", c.demonstrativo_nao_encontrado || 0], ["Falhas suspeitas", c.possivel_falha_coleta || 0], ["Contas esperadas ausentes", c.conta_esperada_ausente || 0]].filter(([, q]) => q > 0);
        area.innerHTML = partes.map(([r, q]) => `<span><strong>${q.toLocaleString("pt-BR")}</strong> ${r}</span>`).join(""); area.hidden = !partes.length;
    }
    function renderizarMatriz(dados) {
        const head = document.getElementById("cabecalho-tabela"), body = document.getElementById("corpo-tabela"); head.innerHTML = ""; body.innerHTML = "";
        const hr = document.createElement("tr"), h0 = document.createElement("th"); h0.textContent = dados.titulo_linha; h0.className = "sticky-label"; hr.appendChild(h0);
        for (const p of dados.periodos) { const th = document.createElement("th"); th.textContent = p.rotulo; th.className = "numeric"; hr.appendChild(th); } head.appendChild(hr);
        const fragmento = document.createDocumentFragment();
        for (const linha of dados.linhas) {
            const tr = document.createElement("tr"), label = document.createElement("td"); label.textContent = linha.rotulo; label.className = `sticky-label hierarchy-level-${linha.nivel || 0}`; label.title = linha.codigo_conta || String(linha.codigo_ibge || ""); tr.appendChild(label);
            for (const p of dados.periodos) { const td = document.createElement("td"), valor = linha.valores[p.id], estado = linha.qualidade?.[p.id]; td.className = "numeric";
                if (valor !== null && valor !== undefined && valor !== "") { td.textContent = formatarValor(valor); if (estado === "zero_publicado") td.classList.add("quality-zero"); }
                else if (qualidade[estado]) { td.textContent = qualidade[estado][0]; td.classList.add("quality-cell", qualidade[estado][1]); td.title = dados.qualidade?.rotulos?.[estado] || qualidade[estado][0]; }
                else td.textContent = "—"; tr.appendChild(td); }
            fragmento.appendChild(tr);
        } body.appendChild(fragmento);
        document.getElementById("resumo-resultado").textContent = `${dados.total_linhas.toLocaleString("pt-BR")} ${dados.escopo === "municipios" ? "municípios" : "contas"} · ${dados.periodos.length} períodos`;
        const contexto = dados.escopo === "municipios" ? dados.conta : `${dados.municipio.nome} - ${dados.municipio.uf}`;
        document.getElementById("titulo-tabela").textContent = `${contexto} — ${dados.coluna.nome}`;
        document.getElementById("regra-periodo").textContent = dados.periodicidade === "anual" ? "Anual: valores publicados no 6º bimestre" : "Bimestral: publicações originais do RREO";
        renderizarResumo(dados); resultadoArea.hidden = false; baixarButton.disabled = false;
    }

    function parametrosConsulta() {
        let inicio = Number(anoInicialInput.value), fim = Number(anoFinalInput.value), bi = 1, bf = 6;
        if (periodicidadeSelect.value === "bimestral") { [inicio, bi] = bimestreInicialSelect.value.split("-").map(Number); [fim, bf] = bimestreFinalSelect.value.split("-").map(Number); }
        return {visao, tipo: tipoSelect.value, escopo, codigo_conta: contaSelect?.value || null, codigo_ibge: municipioSelect?.value || null, coluna_id: colunaSelect.value, periodicidade: periodicidadeSelect.value, ano_inicial: inicio, ano_final: fim, bimestre_inicial: bi, bimestre_final: bf};
    }
    async function consultar() {
        limparErro();
        if (!colunaSelect.value || (!municipal && !contaSelect.value) || (municipal && !municipioSelect.value)) { mostrarErro("Preencha os filtros necessários para a consulta."); return; }
        carregandoArea.hidden = false; resultadoArea.hidden = true; consultarButton.disabled = true; baixarButton.disabled = true;
        try { ultimaConsulta = parametrosConsulta(); const dados = await obterJson("/api/painel/matriz", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(ultimaConsulta)}); renderizarMatriz(dados); }
        catch (erro) { mostrarErro(erro.message); } finally { carregandoArea.hidden = true; consultarButton.disabled = false; }
    }
    async function baixar() {
        if (!ultimaConsulta) return;
        baixarButton.disabled = true;
        try {
            const resposta = await fetch("/api/painel/download", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(ultimaConsulta)});
            if (!resposta.ok) { const e = await resposta.json(); throw new Error(e.erro || "Falha ao gerar Excel."); }
            const blob = await resposta.blob(), url = URL.createObjectURL(blob), a = document.createElement("a");
            a.href = url; a.download = resposta.headers.get("X-Filename") || "financas_municipais.xlsx"; a.click(); URL.revokeObjectURL(url);
        } catch (erro) { mostrarErro(erro.message); } finally { baixarButton.disabled = false; }
    }

    tipoSelect.addEventListener("change", async () => { try { await carregarContas(); await carregarColunas(); await consultar(); } catch (e) { mostrarErro(e.message); } });
    contaSelect?.addEventListener("change", async () => { try { await carregarColunas(); } catch (e) { mostrarErro(e.message); } });
    ufSelect?.addEventListener("change", async () => { try { await carregarMunicipios(); await consultar(); } catch (e) { mostrarErro(e.message); } });
    periodicidadeSelect.addEventListener("change", alternarPeriodicidade);
    formulario.addEventListener("submit", e => { e.preventDefault(); consultar(); });
    baixarButton.addEventListener("click", baixar);
    document.querySelectorAll(".view-tab").forEach(tab => tab.addEventListener("click", async () => {
        document.querySelectorAll(".view-tab").forEach(item => item.classList.toggle("active", item === tab));
        visao = tab.dataset.view; document.getElementById("titulo-painel").textContent = titulos[visao]; resultadoArea.hidden = true; baixarButton.disabled = true;
        try { await carregarColunas(); await consultar(); } catch (e) { mostrarErro(e.message); }
    }));

    (async function inicializar() {
        alternarPeriodicidade(); limparErro();
        try { if (municipal) await carregarUfs(); else await carregarContas(); await carregarColunas(); await consultar(); }
        catch (erro) { mostrarErro(erro.message); }
    })();
});
