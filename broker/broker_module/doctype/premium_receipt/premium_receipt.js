// Native field preview; server validation is authoritative.
(function(){const c=velora.calc;function compute(frm){if(!c.draft(frm,"Premium Receipt"))return;const rs=c.rows(frm,"lines");if(!c.numeric(frm.doc.amount)||rs.some(r=>!c.numeric(r.amount))){c.set(frm,{allocated_total:null,on_account:null});return;}const a=c.round(c.sum(rs,"amount"),2);c.set(frm,{allocated_total:a,on_account:c.round(c.n(frm.doc.amount)-a,2)});}
velora.ui.form.on("Premium Receipt",{amount:compute,lines:compute,table_updated:compute});})();
