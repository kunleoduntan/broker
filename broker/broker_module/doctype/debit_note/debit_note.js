// Cover days and the end date follow each other on the form. The server checks them again on save, so this is only a convenience.
(function(){
  function addDays(iso,n){const d=new Date(iso+"T00:00:00Z");d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);}
  function daysBetween(a,b){return Math.round((Date.parse(b)-Date.parse(a))/86400000)+1;}
  function endFromDays(frm){const d=frm.doc;if(d.policy_start&&d.tenure_days>0)frm.set_value("policy_end",addDays(d.policy_start,d.tenure_days-1));}
  function daysFromEnd(frm){const d=frm.doc;if(d.policy_start&&d.policy_end)frm.set_value("tenure_days",daysBetween(d.policy_start,d.policy_end));}
  velora.ui.form.on("Debit Note",{
    tenure_days:endFromDays,
    policy_end:daysFromEnd,
    policy_start(frm){frm.doc.tenure_days>0?endFromDays(frm):daysFromEnd(frm);}
  });
})();
