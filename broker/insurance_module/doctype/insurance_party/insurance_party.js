// Native form hints; the server creates and syncs the ERP records.
(function(){velora.ui.form.on("Insurance Party",{refresh(frm){
  if(frm.is_new()){frm.set_intro("Saving creates the ERP Customer and/or Supplier for you, in the INSURANCE group. Set the group fields first to use a different group. Roles are optional: they fill in as the party is used on documents.");}
  else if(frm.doc.customer||frm.doc.supplier){frm.set_intro("This party and its ERP "+[frm.doc.customer&&"Customer "+frm.doc.customer,frm.doc.supplier&&"Supplier "+frm.doc.supplier].filter(Boolean).join(" and ")+" are one record: change the name, tax number, email, phone or disabled on either and the other follows.");}
}});})();
