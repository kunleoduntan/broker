// Cover days and the end date follow each other on the form. The server checks them again on save, so this is only a convenience.
(function(){
  function addDays(iso,n){const d=new Date(iso+"T00:00:00Z");d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10);}
  function daysBetween(a,b){return Math.round((Date.parse(b)-Date.parse(a))/86400000)+1;}
  function endFromDays(frm){const d=frm.doc;if(d.start_date&&d.tenure_days>0)frm.set_value("end_date",addDays(d.start_date,d.tenure_days-1));}
  function daysFromEnd(frm){const d=frm.doc;if(d.start_date&&d.end_date)frm.set_value("tenure_days",daysBetween(d.start_date,d.end_date));}
  velora.ui.form.on("Risk Submission",{
    tenure_days:endFromDays,
    end_date:daysFromEnd,
    start_date(frm){frm.doc.tenure_days>0?endFromDays(frm):daysFromEnd(frm);}
  });
})();
